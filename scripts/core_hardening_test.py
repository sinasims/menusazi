"""Stage-1 hardening checks: invitations, stock locking and order lifecycle.

Everything runs inside one transaction and is rolled back at the end.
No real SMS, payment or Telegram call is made (console/dev OTP only).
"""
import os
import sys
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.accounts.models import OTPChallenge, User  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.orders.models import Order, OrderPayment  # noqa: E402
from apps.orders.services import OrderError, create_order, set_order_status  # noqa: E402
from apps.orders.tasks import release_expired_unpaid_orders  # noqa: E402
from apps.tenants.models import Store, StoreMembership  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


def make_user(phone):
    return User.objects.create(phone=phone, is_active=True)


class FakeGateway:
    def __init__(self, *args, **kwargs):
        pass

    def request_payment(self, **kwargs):
        return {'authority': 'STESTHARDEN00000000000000000000', 'code': 100, 'fee': 0}

    def start_url(self, authority):
        return f'https://sandbox.zarinpal.com/pg/StartPay/{authority}'


def place_order(store, product, qty, key, payment_method='cod'):
    with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
        return create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': qty}],
            order_type='delivery', payment_method=payment_method,
            customer_name='تست سختسازی', phone='09120000000',
            address='تهران', idempotency_key=key,
        )[0]


def main():
    with transaction.atomic():
        OTPChallenge.objects.all().delete()
        store = Store.objects.get(slug='cafe')
        owner = User.objects.get(phone='09111517705')
        product = Product.objects.filter(store=store, is_published=True).first()
        product.stock = 10
        product.save(update_fields=['stock'])

        # ---------------------------------------------------------------- #
        # 1. Pending invitation becomes active on web login.
        # ---------------------------------------------------------------- #
        invited = make_user('09137111111')
        StoreMembership.objects.create(
            store=store, user=invited, role=StoreMembership.Role.STAFF,
            status=StoreMembership.Status.INVITED,
        )
        web = Client()
        web.post('/auth/', {'phone': invited.phone})
        code = (web.session.get('otp_challenge') or {}).get('dev_code', '')
        web.post('/auth/verify/', {'code': code})
        invited.refresh_from_db()
        membership = store.memberships.get(user=invited)
        check('web login accepts store invitation',
              membership.status == StoreMembership.Status.ACTIVE,
              membership.status)
        check('invited staff can reach the panel',
              web.get('/dashboard/').status_code == 200)

        # ---------------------------------------------------------------- #
        # 2. API login accepts invitations too.
        # ---------------------------------------------------------------- #
        api_user = make_user('09137222222')
        StoreMembership.objects.create(
            store=store, user=api_user, role=StoreMembership.Role.MANAGER,
            status=StoreMembership.Status.INVITED,
        )
        api = Client()
        r = api.post('/api/v1/auth/otp/request/?debug=1', {'phone': api_user.phone})
        api_code = r.json().get('dev_code', '')
        api.post('/api/v1/auth/otp/verify/', {
            'phone': api_user.phone, 'code': api_code,
        })
        api_user.refresh_from_db()
        check('API login accepts store invitation',
              store.memberships.get(user=api_user).status == StoreMembership.Status.ACTIVE)

        # ---------------------------------------------------------------- #
        # 3. Changing an invited member's role activates the membership.
        # ---------------------------------------------------------------- #
        role_user = make_user('09137333333')
        role_membership = StoreMembership.objects.create(
            store=store, user=role_user, role=StoreMembership.Role.STAFF,
            status=StoreMembership.Status.INVITED,
        )
        owner_client = Client()
        owner_client.force_login(owner)
        owner_client.post(f'/dashboard/staff/{role_membership.pk}/role/', {'role': 'manager'})
        role_membership.refresh_from_db()
        check('role change activates invited member',
              role_membership.status == StoreMembership.Status.ACTIVE
              and role_membership.role == StoreMembership.Role.MANAGER)

        # ---------------------------------------------------------------- #
        # 4. Stock is deducted atomically and over-ordering is rejected.
        # ---------------------------------------------------------------- #
        key = f'hardening-{uuid4().hex}'
        order = place_order(store, product, 6, key)
        product.refresh_from_db()
        check('stock deducted on order', product.stock == 4, f'stock={product.stock}')

        try:
            place_order(store, product, 6, f'{key}-too-much')
            rejected = False
        except OrderError:
            rejected = True
        check('over-ordering rejected', rejected)
        product.refresh_from_db()
        check('rejected order does not touch stock', product.stock == 4)

        # ---------------------------------------------------------------- #
        # 5. Cancellation restores stock exactly once.
        # ---------------------------------------------------------------- #
        set_order_status(order, Order.Status.CANCELLED, note='تست')
        product.refresh_from_db()
        check('cancellation restores stock', product.stock == 10, f'stock={product.stock}')
        set_order_status(order, Order.Status.CANCELLED, note='تست مجدد')
        product.refresh_from_db()
        check('stock restored only once', product.stock == 10, f'stock={product.stock}')

        # ---------------------------------------------------------------- #
        # 6. Forbidden state transitions are refused.
        # ---------------------------------------------------------------- #
        try:
            set_order_status(order, Order.Status.ACCEPTED, note='غیرمجاز')
            blocked = False
        except OrderError:
            blocked = True
        check('cancelled order cannot be accepted', blocked)

        new_order = place_order(store, product, 2, f'{key}-lifecycle')
        try:
            set_order_status(new_order, Order.Status.COMPLETED, note='پرش')
            skipped = False
        except OrderError:
            skipped = True
        check('cannot skip acceptance/preparing', skipped)
        set_order_status(new_order, Order.Status.ACCEPTED, note='مجاز')
        set_order_status(new_order, Order.Status.PREPARING, note='مجاز')
        set_order_status(new_order, Order.Status.READY, note='مجاز')
        set_order_status(new_order, Order.Status.COMPLETED, note='مجاز')
        new_order.refresh_from_db()
        check('valid lifecycle transition works',
              new_order.status == Order.Status.COMPLETED)

        # ---------------------------------------------------------------- #
        # 7. Expired-unpaid release also restores stock.
        # ---------------------------------------------------------------- #
        expired = place_order(store, product, 3, f'{key}-expired', payment_method='online')
        OrderPayment.objects.filter(order=expired).update(status=OrderPayment.Status.FAILED)
        old = timezone.now() - timedelta(minutes=15)
        Order.objects.filter(pk=expired.pk).update(created_at=old)
        result = release_expired_unpaid_orders.apply().get()
        expired.refresh_from_db()
        product.refresh_from_db()
        check('expired unpaid order released', expired.status == Order.Status.CANCELLED, str(result))
        check('expired release restores stock', product.stock == 8, f'stock={product.stock}')

        raise Rollback()


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
