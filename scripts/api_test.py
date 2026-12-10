"""PRD 24 REST API coverage (rolled back at the end)."""
import datetime
import json
import os
import sys
import uuid
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.delivery.models import Courier  # noqa: E402
from apps.discounts.models import Coupon  # noqa: E402
from apps.loyalty.services import adjust_points, profile_for  # noqa: E402
from apps.orders import services as order_services  # noqa: E402
from apps.orders.models import Order, Reservation  # noqa: E402
from apps.tenants.models import Store, StoreDomain, StoreMembership  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


def post(client, url, data):
    return client.post(url, data=json.dumps(data), content_type='application/json')


HIGH_RATES = {
    'DEFAULT_THROTTLE_CLASSES': [
        'apps.api.throttling.APIRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'api': '10000/hour', 'otp': '10000/hour', 'order': '10000/hour',
    },
}


@override_settings(REST_FRAMEWORK=HIGH_RATES)
def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        product = Product.objects.filter(store=store, is_published=True).first()
        product.stock = 500
        product.save(update_fields=['stock'])
        owner = User.objects.get(phone='09111517705')
        staff_membership = store.memberships.filter(role='staff', status='active').first()
        staff = staff_membership.user if staff_membership else owner
        # "cafe" is a reserved subdomain slug, so exercise tenant resolution
        # through a verified custom domain (same path as production).
        host = f'kafeyar-api-{uuid.uuid4().hex[:8]}.test'
        StoreDomain.objects.create(
            domain=host, store=store, verified_at=timezone.now(),
            verification_token=uuid.uuid4().hex, is_primary=True,
        )
        if host not in settings.ALLOWED_HOSTS:
            settings.ALLOWED_HOSTS.append(host)
        client = Client(HTTP_HOST=host)
        anon = Client(HTTP_HOST=host)

        # -------- public catalog -------- #
        check('API store', client.get('/api/v1/store/').status_code == 200)
        products = client.get('/api/v1/catalog/products/')
        check('API products', products.status_code == 200 and len(products.json()) > 0)

        # -------- order lifecycle -------- #
        r = post(client, '/api/v1/orders/', {
            'items': [{'product_id': product.pk, 'quantity': 2}],
            'order_type': 'pickup', 'payment_method': 'counter',
            'customer_name': 'تست API', 'phone': '09140000001',
            'idempotency_key': f'api-{uuid.uuid4().hex}',
        })
        check('API order created', r.status_code == 201 and r.json().get('ok', True),
              str(r.status_code))
        token = r.json().get('token')
        check('API order detail', client.get(f'/api/v1/orders/{token}/').status_code == 200)
        check('API order status',
              client.get(f'/api/v1/orders/{token}/status/').status_code == 200)
        check('API foreign-store token hidden',
              Client(HTTP_HOST='sina.localhost').get(
                  f'/api/v1/orders/{token}/').status_code == 404)

        cancelled = post(client, f'/api/v1/orders/{token}/cancel/', {})
        check('API customer cancel', cancelled.status_code == 200
              and cancelled.json()['status'] == 'cancelled')

        # Payment start with the gateway mocked (no network).
        original = order_services.StoreZarinPalClient.request_payment
        order_services.StoreZarinPalClient.request_payment = (
            lambda self, **kw: {'authority': f'S{uuid.uuid4().hex[:30]}', 'raw': {'code': 100}}
        )
        try:
            pay_order, _ = order_services.create_order(
                store,
                items=[{'product_id': product.pk, 'quantity': 1}],
                order_type='pickup', payment_method='online',
                customer_name='تست پرداخت API', phone='09140000002',
                idempotency_key=f'apipay-{uuid.uuid4().hex}',
            )
            started = post(client, f'/api/v1/payments/{pay_order.token}/start/', {})
        finally:
            order_services.StoreZarinPalClient.request_payment = original
        check('API payment start', started.status_code == 200
              and bool(started.json().get('payment_url')), str(started.status_code))
        check('API payment status', client.get(
            f'/api/v1/payments/{pay_order.token}/status/').status_code == 200)

        # Reservation
        r = post(client, '/api/v1/reservations/', {
            'customer_name': 'تست رزرو API', 'phone': '09140000003',
            'reserve_date': '2026-12-20', 'reserve_time': '19:30', 'party_size': 3,
        })
        check('API reservation created', r.status_code == 201, str(r.status_code))

        # -------- permissions -------- #
        check('management rejects anonymous',
              anon.get('/api/v1/management/orders/').status_code in (401, 403))
        staff_client = Client(HTTP_HOST=host)
        staff_client.force_login(staff)
        check('staff can list orders',
              staff_client.get('/api/v1/management/orders/').status_code == 200)
        check('staff cannot edit products',
              post(staff_client, '/api/v1/management/products/', {
                  'name': 'x', 'price': 1000,
              }).status_code == 403)

        kitchen_user = User.objects.create(
            phone=f'091381{uuid.uuid4().int % 100000:05d}', is_active=True)
        StoreMembership.objects.create(
            store=store, user=kitchen_user, role='kitchen', status='active')
        kitchen_client = Client(HTTP_HOST=host)
        kitchen_client.force_login(kitchen_user)
        check('kitchen can read orders through the API',
              kitchen_client.get('/api/v1/management/orders/').status_code == 200)
        kitchen_order = Order.objects.filter(store=store, status='accepted').first()
        if kitchen_order:
            advanced = post(
                kitchen_client,
                f'/api/v1/management/orders/{kitchen_order.pk}/status/',
                {'status': 'preparing'},
            )
            check('API kitchen can advance to preparing',
                  advanced.status_code == 200
                  and advanced.json()['status'] == 'preparing',
                  str(advanced.status_code))
            ready = post(
                kitchen_client,
                f'/api/v1/management/orders/{kitchen_order.pk}/status/',
                {'status': 'ready'},
            )
            check('API kitchen can mark preparing order ready',
                  ready.status_code == 200 and ready.json()['status'] == 'ready',
                  str(ready.status_code))
            denied = post(
                kitchen_client,
                f'/api/v1/management/orders/{kitchen_order.pk}/status/',
                {'status': 'accepted'},
            )
            check('API kitchen cannot accept an order',
                  denied.status_code == 403
                  and 'دسترسی ندارید' in denied.json().get('detail', ''),
                  str(denied.status_code))
        else:
            check('API kitchen can advance to preparing', False, 'no accepted order')
            check('API kitchen can mark preparing order ready', False,
                  'no accepted order')
            check('API kitchen cannot accept an order', False, 'no accepted order')

        owner_client = Client(HTTP_HOST=host)
        owner_client.force_login(owner)
        check('owner can list orders',
              owner_client.get('/api/v1/management/orders/').status_code == 200)
        check('owner can list tables',
              owner_client.get('/api/v1/management/tables/').status_code == 200)
        check('owner can list reservations',
              owner_client.get('/api/v1/management/reservations/').status_code == 200)
        api_reservation = order_services.create_reservation(
            store,
            customer_name='تست وضعیت رزرو API',
            phone='09140000009',
            reserve_date=timezone.localdate() + datetime.timedelta(days=1),
            reserve_time=timezone.localtime().time().replace(minute=0, second=0),
            party_size=2,
        )
        status_url = (
            f'/api/v1/management/reservations/{api_reservation.pk}/status/'
        )
        check('API confirms a pending reservation',
              post(owner_client, status_url,
                   {'status': Reservation.Status.CONFIRMED}).status_code == 200)
        check('API rejects an invalid reservation transition',
              post(owner_client, status_url,
                   {'status': Reservation.Status.PENDING}).status_code == 400)
        check('owner can list deliveries',
              owner_client.get('/api/v1/management/deliveries/').status_code == 200)
        check('owner can see delivery options',
              owner_client.get('/api/v1/management/delivery-options/').status_code == 200)
        api_courier = Courier.objects.create(
            store=store, name=f'API پیک {uuid.uuid4().hex[:6]}',
            phone=f'0912{uuid.uuid4().int % 10000000:07d}', is_active=True,
        )
        api_delivery_order = order_services.create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='delivery', payment_method='cod',
            customer_name='تست پیک API', phone='09140000004', address='تهران',
            idempotency_key=f'api-delivery-{uuid.uuid4().hex}',
        )[0]
        assign_url = (
            f'/api/v1/management/deliveries/{api_delivery_order.pk}/assign/'
        )
        blocked = post(owner_client, assign_url, {'courier_id': api_courier.pk})
        check('API rejects courier assignment before acceptance',
              blocked.status_code == 400
              and 'تایید نشده' in blocked.json().get('detail', ''),
              str(blocked.status_code))
        order_services.set_order_status(api_delivery_order, Order.Status.ACCEPTED)
        allowed = post(owner_client, assign_url, {'courier_id': api_courier.pk})
        check('API assigns courier after acceptance',
              allowed.status_code == 200
              and allowed.json().get('courier_name') == api_courier.name,
              str(allowed.status_code))
        check('owner can read settings',
              owner_client.get('/api/v1/management/settings/').status_code == 200)
        report = owner_client.get('/api/v1/management/reports/?days=7')
        check('owner can read reports', report.status_code == 200
              and 'daily_sales' in report.json(), str(report.status_code))
        assistant = post(owner_client, '/api/v1/management/assistant/', {})
        check('owner can read assistant insights', assistant.status_code == 200
              and 'insights' in assistant.json(), str(assistant.status_code))

        created_product = post(owner_client, '/api/v1/management/products/', {
            'name': f'API محصول {uuid.uuid4().hex[:6]}', 'price': 12000,
            'stock': 5, 'is_published': False,
        })
        check('owner can create product', created_product.status_code == 201,
              str(created_product.status_code))
        if created_product.status_code == 201:
            pid = created_product.json()['id']
            patched = owner_client.patch(
                f'/api/v1/management/products/{pid}/',
                data=json.dumps({'is_published': True}),
                content_type='application/json',
            )
            check('owner can patch product', patched.status_code == 200
                  and patched.json()['is_published'] is True)

        # Status changes from the management API go through the same guard.
        order = Order.objects.filter(store=store, status='awaiting_acceptance').first()
        if order:
            changed = post(owner_client, f'/api/v1/management/orders/{order.pk}/status/',
                           {'status': 'accepted'})
            check('API management status change', changed.status_code == 200
                  and changed.json()['status'] == 'accepted')
            invalid = post(owner_client, f'/api/v1/management/orders/{order.pk}/status/',
                           {'status': 'completed'})
            check('API rejects illegal transition', invalid.status_code == 400)
        else:
            check('API management status change', False, 'no awaiting order')
            check('API rejects illegal transition', False, 'no awaiting order')

        # -------- OTP-gated loyalty redemption -------- #
        redeem_phone = '09140000009'
        profile = profile_for(store, redeem_phone)
        adjust_points(profile, 2000, note='تست API')
        codes = []

        def fake_send(phone, code, purpose):
            codes.append(code)
            return code

        with patch('apps.accounts.services.send_otp', side_effect=fake_send):
            otp_request = post(client, '/api/v1/loyalty/otp/request/?debug=1',
                               {'phone': redeem_phone})
        check('loyalty OTP requested', otp_request.status_code == 200
              and bool(otp_request.json().get('dev_code')))
        if otp_request.status_code == 200:
            code = otp_request.json()['dev_code']
            redeemed = post(client, '/api/v1/loyalty/redeem/', {
                'phone': redeem_phone, 'code': code, 'points': 1000,
            })
            check('loyalty points redeemed to coupon', redeemed.status_code == 200
                  and redeemed.json().get('amount') == 100000, str(redeemed.status_code))
            profile.refresh_from_db()
            check('redeemed points debited from ledger', profile.points == 1000)
            coupon_code = redeemed.json().get('code')
            check('loyalty coupon created',
                  Coupon.objects.filter(store=store, code=coupon_code).exists())
            # Use quantity 10 to exceed the 100,000 coupon value (product price ~10,000)
            applied = post(client, '/api/v1/orders/', {
                'items': [{'product_id': product.pk, 'quantity': 10}],
                'order_type': 'pickup', 'payment_method': 'counter',
                'customer_name': 'تست کوپن API', 'phone': redeem_phone,
                'coupon_code': coupon_code,
                'idempotency_key': f'loyapi-{uuid.uuid4().hex}',
            })
            applied_data = applied.json()
            check('loyalty coupon works at API checkout',
                  applied.status_code == 201
                  and int(applied_data.get('discount_amount') or 0) == 100000,
                  f'{applied.status_code} discount={applied_data.get("discount_amount")} '
                  f'detail={applied_data.get("detail", "")}')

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
