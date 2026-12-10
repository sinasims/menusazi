"""Delivery/courier integration checks (PRD section 13).

Everything runs inside one transaction and is rolled back at the end: no
zones, couriers or orders created here survive the script.
"""
import os
import random
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.models import AnonymousUser  # noqa: E402
from django.db import transaction  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.delivery.models import Courier, Delivery, DeliveryZone  # noqa: E402
from apps.delivery.services import (  # noqa: E402
    DeliveryError, assign_courier, courier_can_see, ensure_delivery,
    set_delivery_status, zone_fee_for,
)
from apps.orders.models import Order, StoreOrderSettings  # noqa: E402
from apps.orders.services import create_order, set_order_status  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:56} {detail}')


class Rollback(Exception):
    pass


def fresh_phone():
    while True:
        phone = f'09{random.randint(100000000, 999999999)}'
        if not get_user_model().objects.filter(phone=phone).exists():
            return phone


def place_order(store, product, key, *, order_type='delivery', payment_method='cod'):
    return create_order(
        store,
        items=[{'product_id': product.pk, 'quantity': 1}],
        order_type=order_type,
        payment_method=payment_method,
        customer_name='تست ارسال',
        phone='09120000000',
        address='تهران، خیابان تست' if order_type == Order.OrderType.DELIVERY else '',
        idempotency_key=key,
    )[0]


def refuses(label, fn):
    try:
        fn()
    except DeliveryError as exc:
        check(label, True, str(exc)[:60])
        return
    check(label, False, 'خطای مورد انتظار رخ نداد')


def main():
    with transaction.atomic():
        run = uuid4().hex[:8]
        store = Store.objects.get(slug='cafe')
        product = Product.objects.filter(store=store, is_published=True).first()
        if product is None:
            raise SystemExit('no published product in store "cafe" — run seed_dev.py first')
        product.stock = 10
        product.save(update_fields=['stock'])

        cfg = StoreOrderSettings.get_for_store(store)
        cfg.delivery_fee = Decimal('12000')
        cfg.min_order_amount = Decimal('1000')
        cfg.save(update_fields=['delivery_fee', 'min_order_amount', 'updated_at'])

        # ---------------------------------------------------------------- #
        # 1. Zone pricing
        # ---------------------------------------------------------------- #
        zone = DeliveryZone.objects.create(
            store=store, name=f'منطقه تست {run}', fee=Decimal('15000'),
            min_order=Decimal('50000'), free_over=Decimal('200000'),
            estimated_minutes=35,
        )
        check('zone created for store', zone.store_id == store.pk)
        check('zone fee', zone_fee_for(store, Decimal('100000'), zone) == Decimal('15000'))
        check('free over returns zero', zone_fee_for(store, Decimal('200000'), zone) == Decimal('0'))
        refuses('below min_order refused',
                lambda: zone_fee_for(store, Decimal('40000'), zone))
        def inactive_zone_fee():
            DeliveryZone.objects.filter(pk=zone.pk).update(is_active=False)
            zone.refresh_from_db()
            return zone_fee_for(store, Decimal('100000'), zone)

        refuses('inactive zone refused', inactive_zone_fee)
        DeliveryZone.objects.filter(pk=zone.pk).update(is_active=True)
        zone.refresh_from_db()
        foreign = DeliveryZone(name='بیگانه', store_id=10 ** 9)
        refuses('foreign zone refused',
                lambda: zone_fee_for(store, Decimal('100000'), foreign))
        check('zone=None falls back to store settings',
              zone_fee_for(store, Decimal('100000')) == Decimal('12000'))

        # ---------------------------------------------------------------- #
        # 2. ensure_delivery
        # ---------------------------------------------------------------- #
        courier_user = get_user_model().objects.create_user(
            phone=fresh_phone(), password=None, is_active=True,
        )
        other_user = get_user_model().objects.create_user(
            phone=fresh_phone(), password=None, is_active=True,
        )
        courier = Courier.objects.create(
            store=store, name='پیک تست', phone='09123456789',
            user=courier_user, is_active=True,
        )
        other_courier = Courier.objects.create(
            store=store, name='پیک دوم', phone='09123456788',
            user=other_user, is_active=True,
        )

        order = place_order(store, product, f'delivery-{run}')
        delivery = ensure_delivery(order)
        check('ensure_delivery creates pending assignment',
              delivery.status == Delivery.Status.PENDING_ASSIGNMENT
              and delivery.store_id == store.pk)
        check('ensure_delivery is idempotent',
              ensure_delivery(order).pk == delivery.pk)
        check('reverse relation available',
              Delivery.objects.filter(order=order, pk=delivery.pk).exists())

        pickup = place_order(
            store, product, f'pickup-{run}',
            order_type=Order.OrderType.PICKUP, payment_method='counter',
        )
        refuses('non-delivery order refused', lambda: ensure_delivery(pickup))

        # ---------------------------------------------------------------- #
        # 3. Assignment — only after the store accepts the order
        # ---------------------------------------------------------------- #
        refuses('assignment before acceptance refused',
                lambda: assign_courier(order, courier))
        try:
            assign_courier(order, courier)
        except DeliveryError as exc:
            check('pre-acceptance error explains the reason',
                  'تایید نشده' in str(exc), str(exc))
        set_order_status(order, Order.Status.ACCEPTED)
        delivery = assign_courier(order, courier)
        check('assign sets courier/status/time',
              delivery.courier_id == courier.pk
              and delivery.status == Delivery.Status.ASSIGNED
              and delivery.assigned_at is not None)
        refuses('double assignment refused', lambda: assign_courier(order, other_courier))
        foreign_courier = Courier(name='پیک بیگانه', phone='09120000001', store_id=10 ** 9)
        refuses('foreign courier refused', lambda: assign_courier(order, foreign_courier))

        # ---------------------------------------------------------------- #
        # 4. Allowed / forbidden status transitions
        # ---------------------------------------------------------------- #
        delivery = set_delivery_status(order, Delivery.Status.PICKED_UP)
        check('picked_up sets timestamp', delivery.picked_up_at is not None)
        set_delivery_status(order, Delivery.Status.IN_TRANSIT)
        delivery = set_delivery_status(order, Delivery.Status.DELIVERED)
        check('delivered sets timestamp', delivery.delivered_at is not None)
        refuses('delivered -> in_transit refused',
                lambda: set_delivery_status(order, Delivery.Status.IN_TRANSIT))
        refuses('skip to delivered refused',
                lambda: set_delivery_status(order, Delivery.Status.DELIVERED))

        # ---------------------------------------------------------------- #
        # 5. Cancellation path and courier visibility
        # ---------------------------------------------------------------- #
        order2 = place_order(store, product, f'delivery-cancel-{run}')
        refuses('delivery progress before acceptance refused',
                lambda: set_delivery_status(order2, Delivery.Status.ASSIGNED))
        delivery2 = set_delivery_status(order2, Delivery.Status.CANCELLED)
        check('pending -> cancelled allowed',
              delivery2.status == Delivery.Status.CANCELLED)
        refuses('cancelled -> assigned refused',
                lambda: set_delivery_status(order2, Delivery.Status.ASSIGNED))

        check('assigned courier sees order', courier_can_see(courier_user, order))
        check('courier instance accepted', courier_can_see(courier, order))
        check('other user cannot see order', not courier_can_see(other_user, order))
        check('anonymous cannot see order', not courier_can_see(AnonymousUser(), order))
        check('cancelled order hidden from courier',
              not courier_can_see(courier_user, order2))

        # ---------------------------------------------------------------- #
        # 6. Failed -> reassign, inactive courier guard
        # ---------------------------------------------------------------- #
        order3 = place_order(store, product, f'delivery-failed-{run}')
        set_order_status(order3, Order.Status.ACCEPTED)
        set_delivery_status(order3, Delivery.Status.ASSIGNED)
        set_delivery_status(order3, Delivery.Status.PICKED_UP)
        set_delivery_status(order3, Delivery.Status.IN_TRANSIT)
        delivery3 = set_delivery_status(order3, Delivery.Status.FAILED)
        check('in_transit -> failed allowed', delivery3.status == Delivery.Status.FAILED)
        check('failed order hidden from courier', not courier_can_see(courier_user, order3))

        Courier.objects.filter(pk=courier.pk).update(is_active=False)
        refuses('inactive courier refused', lambda: assign_courier(order3, courier))
        Courier.objects.filter(pk=courier.pk).update(is_active=True)
        delivery3 = assign_courier(order3, courier)
        check('failed -> assigned via reassignment',
              delivery3.status == Delivery.Status.ASSIGNED
              and delivery3.courier_id == courier.pk)
        check('reassigned courier sees order again', courier_can_see(courier_user, order3))

        check('delivery rows scoped to store',
              not Delivery.objects.exclude(store=store).filter(
                  pk__in=[delivery.pk, delivery3.pk],
              ).exists())

        services_src = (Path(__file__).resolve().parents[1] / 'apps' / 'delivery'
                        / 'services.py').read_text(encoding='utf-8')
        check('assignment and status changes lock the delivery row',
              services_src.count('select_for_update()') >= 2)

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
