"""Panel order status/payment controls, thermal print links and staff editing.

Runs inside one transaction and rolls everything back (demo data untouched).
"""
import os
import sys
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from apps.accounts.models import OTPChallenge  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.delivery.models import Courier, Delivery  # noqa: E402
from apps.delivery.services import set_delivery_status  # noqa: E402
from apps.orders.models import Order, OrderPayment  # noqa: E402
from apps.orders.services import (  # noqa: E402
    ALLOWED_TRANSITIONS, create_order, set_order_status,
)
from apps.tenants.models import Store, StoreMembership  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


class FakeGateway:
    verify_ok = False

    def __init__(self, *args, **kwargs):
        pass

    def request_payment(self, **kwargs):
        return {'authority': 'STESTPANEL0000000000000000000', 'code': 100, 'fee': 0}

    def start_url(self, authority):
        return f'https://sandbox.zarinpal.com/pg/StartPay/{authority}'

    def verify(self, amount, authority):
        if FakeGateway.verify_ok:
            return {'ok': True, 'ref_id': 'PANELTESTREF', 'raw': {}}
        return {'ok': False, 'raw': {}}


def make_user(phone, **extra):
    return get_user_model().objects.create(phone=phone, is_active=True, **extra)


def place_order(store, product, method, key):
    with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
        return create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='delivery', payment_method=method,
            customer_name='تست پنل', phone='09120009999',
            address='تهران', idempotency_key=key,
        )[0]


def with_authority(order):
    """A real online order gets its authority from /pay/start/; emulate it."""
    OrderPayment.objects.filter(order=order).update(
        authority='STESTPANEL0000000000000000000',
    )
    return order


def main():
    with transaction.atomic():
        OTPChallenge.objects.all().delete()
        store = Store.objects.get(slug='cafe')
        owner = get_user_model().objects.get(phone='09111517705')
        staff_user = make_user('09137444444')
        manager_user = make_user('09137555555', first_name='مدیر')
        staff_member = StoreMembership.objects.create(
            store=store, user=staff_user, role=StoreMembership.Role.STAFF,
            status=StoreMembership.Status.ACTIVE,
        )
        StoreMembership.objects.create(
            store=store, user=manager_user, role=StoreMembership.Role.MANAGER,
            status=StoreMembership.Status.ACTIVE,
        )
        product = Product.objects.filter(store=store, is_published=True).first()
        product.stock = 50
        product.save(update_fields=['stock'])

        owner_client = Client()
        owner_client.force_login(owner)
        staff_client = Client()
        staff_client.force_login(staff_user)
        manager_client = Client()
        manager_client.force_login(manager_user)

        # 1. Unpaid online orders can be accepted/rejected (PRD 10.1).
        check('unpaid order may be accepted at service level',
              Order.Status.ACCEPTED in ALLOWED_TRANSITIONS[Order.Status.PENDING_PAYMENT]
              and Order.Status.REJECTED in ALLOWED_TRANSITIONS[Order.Status.PENDING_PAYMENT])
        unpaid = place_order(store, product, 'online', f'panel-{uuid4().hex}')
        detail = owner_client.get(f'/dashboard/orders/{unpaid.pk}/')
        check('detail offers accepted state for unpaid order',
              'value="accepted"' in detail.content.decode())
        r = owner_client.post(
            f'/dashboard/orders/{unpaid.pk}/status/', {'status': 'accepted'},
        )
        unpaid.refresh_from_db()
        check('owner can accept unpaid order', r.status_code == 302
              and unpaid.status == Order.Status.ACCEPTED
              and unpaid.payment_status == Order.PaymentStatus.UNPAID,
              f'{unpaid.status}/{unpaid.payment_status}')

        # 2. Inline dropdown on the orders list.
        inline = place_order(store, product, 'online', f'panel-inline-{uuid4().hex}')
        r = owner_client.post('/dashboard/orders/', {
            'form': 'status', 'order_id': inline.pk,
            f'status-{inline.pk}-status': 'accepted', 'back': 'accepted',
        })
        inline.refresh_from_db()
        check('inline status dropdown saves', r.status_code == 302
              and inline.status == Order.Status.ACCEPTED)
        check('inline update keeps the active filter', '?status=accepted' in r['Location'])

        # 2b. Kitchen keeps its own page after changing a status; detail still
        # returns to detail; unsafe redirect targets are ignored.
        kitchen_order = place_order(store, product, 'cod', f'panel-kitchen-{uuid4().hex}')
        r = owner_client.post(f'/dashboard/orders/{kitchen_order.pk}/status/', {
            'status': 'accepted', 'back': '/dashboard/orders/kitchen/',
        })
        check('kitchen status button stays on the kitchen board',
              r.status_code == 302
              and r['Location'] == '/dashboard/orders/kitchen/',
              r.get('Location', ''))
        detail_order = place_order(store, product, 'cod', f'panel-detail-{uuid4().hex}')
        r = owner_client.post(f'/dashboard/orders/{detail_order.pk}/status/',
                              {'status': 'accepted'})
        check('detail status button still returns to detail',
              r.status_code == 302
              and r['Location'] == f'/dashboard/orders/{detail_order.pk}/',
              r.get('Location', ''))
        unsafe_order = place_order(store, product, 'cod', f'panel-unsafe-{uuid4().hex}')
        r = owner_client.post(f'/dashboard/orders/{unsafe_order.pk}/status/', {
            'status': 'accepted', 'back': 'https://example.com/steal',
        })
        check('external redirect target is rejected',
              r.status_code == 302
              and r['Location'] == f'/dashboard/orders/{unsafe_order.pk}/',
              r.get('Location', ''))

        # 3. Manual payment status for cash/counter orders.
        cash = place_order(store, product, 'cod', f'panel-cash-{uuid4().hex}')
        r = owner_client.post(f'/dashboard/orders/{cash.pk}/payment/',
                              {'payment_status': 'paid'})
        cash.refresh_from_db()
        check('owner can mark counter order paid', r.status_code == 302
              and cash.payment_status == Order.PaymentStatus.PAID)

        # 4. Online payments are never marked paid without gateway confirmation.
        online = with_authority(place_order(
            store, product, 'online', f'panel-online-{uuid4().hex}',
        ))
        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            r = owner_client.post(f'/dashboard/orders/{online.pk}/payment/',
                                  {'payment_status': 'paid'})
        online.refresh_from_db()
        body = owner_client.get(f'/dashboard/orders/{online.pk}/').content.decode()
        check('unverified online payment is rejected',
              online.payment_status == Order.PaymentStatus.UNPAID
              and 'درگاه' in body, str(online.payment_status))

        FakeGateway.verify_ok = True
        confirmed = with_authority(place_order(
            store, product, 'online', f'panel-ok-{uuid4().hex}',
        ))
        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            r = owner_client.post(f'/dashboard/orders/{confirmed.pk}/payment/',
                                  {'payment_status': 'paid'})
        confirmed.refresh_from_db()
        payment = OrderPayment.objects.get(order=confirmed)
        check('gateway-verified online payment becomes paid',
              r.status_code == 302
              and confirmed.payment_status == Order.PaymentStatus.PAID
              and payment.ref_id == 'PANELTESTREF',
              f'{confirmed.payment_status}/{payment.status}')
        check('paid online order is accepted automatically',
              confirmed.status == Order.Status.ACCEPTED
              and confirmed.accepted_at is not None,
              confirmed.status)
        FakeGateway.verify_ok = False

        # 5. Staff can change order status but not payment status.
        staff_order = place_order(store, product, 'cod', f'panel-staff-{uuid4().hex}')
        r = staff_client.post(f'/dashboard/orders/{staff_order.pk}/status/',
                              {'status': 'accepted'})
        staff_order.refresh_from_db()
        check('staff can change order status',
              r.status_code == 302 and staff_order.status == Order.Status.ACCEPTED)
        r = staff_client.post(f'/dashboard/orders/{staff_order.pk}/payment/',
                              {'payment_status': 'paid'})
        check('staff cannot change payment status', r.status_code == 403)

        manager_order = place_order(store, product, 'cod', f'panel-mgr-{uuid4().hex}')
        r = manager_client.post(f'/dashboard/orders/{manager_order.pk}/payment/',
                                {'payment_status': 'paid'})
        manager_order.refresh_from_db()
        check('manager can change payment status', r.status_code == 302
              and manager_order.payment_status == Order.PaymentStatus.PAID)

        # 5b. Inline courier assignment lives in the orders list.
        courier = Courier.objects.create(
            store=store, name=f'پیک پنل {uuid4().hex[:6]}',
            phone='09127000000', is_active=True,
        )
        assignable = place_order(store, product, 'cod', f'panel-assign-{uuid4().hex}')
        delivery = Delivery.objects.get(order=assignable)
        check('assign form is hidden before the store accepts',
              f'name="assign-{assignable.pk}-courier"'
              not in owner_client.get('/dashboard/orders/').content.decode())
        early = owner_client.post('/dashboard/orders/', {
            'form': 'assign', 'order_id': assignable.pk,
            f'assign-{assignable.pk}-courier': courier.pk, 'back': '',
        }, follow=True)
        delivery.refresh_from_db()
        check('inline assignment before acceptance is rejected',
              delivery.courier_id is None and 'تایید نشده' in early.content.decode())
        set_order_status(assignable, Order.Status.ACCEPTED)
        check('assignable delivery shows the courier form in the list',
              f'name="assign-{assignable.pk}-courier"'
              in owner_client.get('/dashboard/orders/').content.decode())
        r = owner_client.post('/dashboard/orders/', {
            'form': 'assign', 'order_id': assignable.pk,
            f'assign-{assignable.pk}-courier': courier.pk,
            'back': 'preparing', 'page': '2',
        })
        delivery.refresh_from_db()
        check('owner assigns courier inline from the orders list',
              r.status_code == 302 and delivery.courier_id == courier.pk
              and delivery.status == Delivery.Status.ASSIGNED,
              f'{r.status_code}/{delivery.status}')
        check('inline assignment keeps filter and page',
              '?status=preparing&page=2' in r['Location'], r.get('Location', ''))

        # 5c. Courier progress (pickup / delivery) is visible on list and detail.
        set_delivery_status(assignable, Delivery.Status.PICKED_UP)
        assignable.refresh_from_db()
        detail_html = owner_client.get(
            f'/dashboard/orders/{assignable.pk}/',
        ).content.decode()
        check('detail shows the live delivery card with courier and status',
              'id="order-delivery-status"' in detail_html
              and courier.name in detail_html
              and str(Delivery.Status.PICKED_UP.label) in detail_html)
        listing_html = owner_client.get('/dashboard/orders/').content.decode()
        check('list shows the courier pickup status',
              str(Delivery.Status.PICKED_UP.label) in listing_html)

        # 6. Print links on list + detail, and thermal paper size in print CSS.
        listing = owner_client.get('/dashboard/orders/').content.decode()
        check('list has thermal print link per order',
              f'/dashboard/orders/{unpaid.pk}/receipt/?paper=80' in listing
              and 'autoprint=1' in listing)
        detail = owner_client.get(f'/dashboard/orders/{unpaid.pk}/').content.decode()
        check('detail has 80mm and 58mm print links',
              f'/dashboard/orders/{unpaid.pk}/receipt/?paper=80' in detail
              and f'/dashboard/orders/{unpaid.pk}/receipt/?paper=58' in detail)
        receipt80 = owner_client.get(
            f'/dashboard/orders/{unpaid.pk}/receipt/?paper=80',
        ).content.decode()
        receipt58 = owner_client.get(
            f'/dashboard/orders/{unpaid.pk}/receipt/?paper=58&autoprint=1',
        ).content.decode()
        check('80mm print page size', '@page { size: 80mm auto; margin: 0; }' in receipt80)
        check('58mm print page size', '@page { size: 58mm auto; margin: 0; }' in receipt58)
        check('autoprint opens the print dialog',
              'window.print()' in receipt58
              and 'window.print()' not in receipt80)

        # 7. Staff name editing (phone is never exposed or changed).
        member = StoreMembership.objects.get(pk=staff_member.pk)
        edit_get = owner_client.get(f'/dashboard/staff/{member.pk}/edit/')
        check('staff edit page opens', edit_get.status_code == 200
              and 'ویرایش نام عضو' in edit_get.content.decode())
        check('phone is read-only on edit page',
              '<input' not in edit_get.content.decode().split('شماره موبایل:')[-1][:200])
        r = owner_client.post(f'/dashboard/staff/{member.pk}/edit/', {
            'first_name': 'نام جدید', 'last_name': 'فامیلی جدید', 'phone': '09139999999',
        })
        staff_user.refresh_from_db()
        check('staff name saved', r.status_code == 302
              and staff_user.first_name == 'نام جدید'
              and staff_user.last_name == 'فامیلی جدید')
        check('staff phone unchanged', staff_user.phone == '09137444444')

        other_store = Store.objects.get(slug='sina')
        outsider = make_user('09137666666')
        outsider_member = StoreMembership.objects.create(
            store=other_store, user=outsider, role=StoreMembership.Role.STAFF,
            status=StoreMembership.Status.ACTIVE,
        )
        r = owner_client.get(f'/dashboard/staff/{outsider_member.pk}/edit/')
        check('cannot edit a member of another store', r.status_code == 404)
        r = staff_client.get(f'/dashboard/staff/{member.pk}/edit/')
        check('staff role cannot open staff editor', r.status_code == 403)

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
