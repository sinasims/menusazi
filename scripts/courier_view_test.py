"""Courier-only assigned-orders page (PRD 13) — rolled back at the end."""
import os
import random
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.delivery.models import Courier, Delivery  # noqa: E402
from apps.delivery.services import assign_courier  # noqa: E402
from apps.orders.models import Order  # noqa: E402
from apps.orders.services import create_order, set_order_status  # noqa: E402
from apps.tenants.models import Store, StoreMembership  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


def fresh_phone():
    while True:
        phone = f'09{random.randint(100000000, 999999999)}'
        if not get_user_model().objects.filter(phone=phone).exists():
            return phone


def place_order(store, product, key):
    return create_order(
        store,
        items=[{'product_id': product.pk, 'quantity': 1}],
        order_type=Order.OrderType.DELIVERY,
        payment_method=Order.PaymentMethod.COD,
        customer_name='تست پیک', phone='09120000000',
        address='تهران، خیابان تست', idempotency_key=key,
    )[0]


def main():
    with transaction.atomic():
        run = uuid4().hex[:8]
        store = Store.objects.get(slug='cafe')
        product = store.products.filter(is_published=True).first()
        product.stock = 20
        product.save(update_fields=['stock'])

        courier_user = get_user_model().objects.create_user(phone=fresh_phone(), password=None)
        other_user = get_user_model().objects.create_user(phone=fresh_phone(), password=None)
        plain_user = get_user_model().objects.create_user(phone=fresh_phone(), password=None)
        courier = Courier.objects.create(
            store=store, name=f'پیک صفحه {run}', phone='09129999999',
            user=courier_user, is_active=True,
        )
        other_courier = Courier.objects.create(
            store=store, name=f'پیک دوم {run}', phone='09128888888',
            user=other_user, is_active=True,
        )

        assigned_order = place_order(store, product, f'courier-view-{run}')
        set_order_status(assigned_order, Order.Status.ACCEPTED)
        assign_courier(assigned_order, courier)
        other_order = place_order(store, product, f'courier-other-{run}')
        set_order_status(other_order, Order.Status.ACCEPTED)
        assign_courier(other_order, other_courier)
        unassigned_order = place_order(store, product, f'courier-pending-{run}')

        client = Client()
        client.force_login(courier_user)
        page = client.get('/courier/')
        body = page.content.decode()
        check('courier page renders', page.status_code == 200, str(page.status_code))
        check('assigned order visible', assigned_order.order_no in body)
        check("other courier's order hidden", other_order.order_no not in body)
        check('unassigned order hidden', unassigned_order.order_no not in body)
        check('courier page opens a private live socket',
              'KAFEYAR_COURIER_LIVE' in body
              and 'courier-live.js?v=20261130a' in body
              and 'storeSlug: "cafe"' in body)
        check('courier list is a live-patch fragment',
              'id="courier-orders-list"' in body)
        courier_js = (Path(__file__).resolve().parents[1] / 'static' / 'src'
                      / 'courier-live.js').read_text(encoding='utf-8')
        check('courier live updates never fetch or reload',
              'fetch(' not in courier_js
              and 'window.location.reload' not in courier_js
              and 'refreshInPlace' not in courier_js
              and 'applyDeliveryPatch' in courier_js
              and 'live.snapshot' in courier_js)
        check('courier snapshot reconciles stale cards',
              'courier_visible === false' in courier_js
              and 'removeDeliveryCards' in courier_js
              and 'data-delivery-id' in courier_js)

        # A courier may advance their own delivery one legal step at a time.
        delivery = Delivery.objects.get(order=assigned_order)
        r = client.post('/courier/', {
            'delivery_id': delivery.pk, 'status': Delivery.Status.PICKED_UP,
        })
        delivery.refresh_from_db()
        check('courier may pick up assigned order',
              r.status_code == 302 and delivery.status == Delivery.Status.PICKED_UP)
        r = client.post('/courier/', {
            'delivery_id': delivery.pk, 'status': Delivery.Status.DELIVERED,
        })
        delivery.refresh_from_db()
        check('courier cannot skip lifecycle steps',
              delivery.status == Delivery.Status.PICKED_UP)
        r = client.post('/courier/', {
            'delivery_id': Delivery.objects.get(order=other_order).pk,
            'status': Delivery.Status.PICKED_UP,
        })
        check("courier cannot touch another courier's order", r.status_code == 404)

        # Non-couriers get an empty page, never someone else's data.
        plain_client = Client()
        plain_client.force_login(plain_user)
        empty = plain_client.get('/courier/')
        check('non-courier sees empty state',
              empty.status_code == 200 and 'هیچ حساب پیک' in empty.content.decode())
        check('anonymous redirected to login',
              Client().get('/courier/').status_code == 302)

        # Sidebar link is present for a courier who also has panel access.
        StoreMembership.objects.create(
            store=store, user=courier_user, role='staff', status='active',
        )
        dashboard = client.get('/dashboard/')
        check('courier link shown in dashboard sidebar',
              dashboard.status_code == 200
              and 'سفارشهای پیک من' in dashboard.content.decode(), str(dashboard.status_code))
        StoreMembership.objects.create(
            store=store, user=plain_user, role='staff', status='active',
        )
        plain_membership_client = Client()
        plain_membership_client.force_login(plain_user)
        other_dashboard = plain_membership_client.get('/dashboard/')
        check('courier link hidden from non-couriers',
              other_dashboard.status_code == 200
              and 'سفارشهای پیک من' not in other_dashboard.content.decode())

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
