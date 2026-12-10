"""PRD 13–15 + 19 checkout integration (rolled back at the end)."""
import os
import sys
import uuid
from unittest.mock import patch  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.delivery.models import Courier, Delivery, DeliveryZone  # noqa: E402
from apps.discounts.models import Coupon, CouponUse  # noqa: E402
from apps.inventory.models import Ingredient, RecipeItem  # noqa: E402
from apps.loyalty.models import CustomerProfile  # noqa: E402
from apps.orders.models import Order  # noqa: E402
from apps.orders.services import OrderError, create_order, set_order_status  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


def key():
    return f'mod-{uuid.uuid4().hex}'


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        product = Product.objects.filter(store=store, is_published=True).first()
        product.stock = 500
        product.save(update_fields=['stock'])
        phone = '09130000077'

        # ---------------- delivery zone pricing + assignment row ------------ #
        zone = DeliveryZone.objects.create(
            store=store, name=f' integr zone {key()}', fee=12000,
            min_order=1000, estimated_minutes=25,
        )
        delivery_order, created = create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 2}],
            order_type='delivery', payment_method='cod',
            customer_name='تست ارسال', phone=phone, address='تهران',
            delivery_zone=zone.pk, idempotency_key=key(),
        )
        check('delivery order created', created)
        check('zone fee applied to total',
              delivery_order.delivery_fee == zone.fee, str(delivery_order.delivery_fee))
        check('delivery assignment row exists',
              Delivery.objects.filter(order=delivery_order, zone=zone).exists())
        check('delivery starts pending assignment',
              delivery_order.delivery_assignment.status == 'pending_assignment')

        # ---------------- recipe deduction + restoration ------------------- #
        ingredient = Ingredient.objects.create(
            store=store, name=f' integr ingredient {key()}',
            unit='gr', current_stock=1000, min_stock=100,
        )
        RecipeItem.objects.create(product=product, ingredient=ingredient, quantity=5)
        coupon = Coupon.objects.create(
            store=store, code=f'INTEG{uuid.uuid4().hex[:6].upper()}',
            kind='amount', value=10000, min_order=0,
            usage_limit=5, per_customer_limit=2,
        )
        order, created = create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 3}],
            order_type='pickup', payment_method='counter',
            customer_name='تست کوپن', phone=phone,
            coupon_code=coupon.code, idempotency_key=key(),
        )
        check('coupon order created', created)
        check('coupon discount stored on order', order.discount_amount == 10000,
              str(order.discount_amount))
        check('total reduced by coupon',
              order.total_amount == order.items_amount - 10000, str(order.total_amount))
        check('coupon not consumed before acceptance',
              not CouponUse.objects.filter(order=order).exists())
        coupon.refresh_from_db()
        check('coupon slot still free before acceptance', coupon.used_count == 0,
              str(coupon.used_count))

        # PRD 15.3 — the coupon is consumed only once the store accepts.
        order = set_order_status(order, 'accepted')
        check('coupon committed on acceptance',
              CouponUse.objects.filter(order=order, coupon=coupon, amount=10000).exists())
        coupon.refresh_from_db()
        check('coupon usage counter incremented on acceptance', coupon.used_count == 1,
              str(coupon.used_count))
        ingredient.refresh_from_db()
        check('recipe ingredient deducted', ingredient.current_stock == 985,
              str(ingredient.current_stock))

        set_order_status(order, 'accepted')
        set_order_status(order, 'preparing')
        set_order_status(order, 'ready')
        set_order_status(order, 'completed')
        profile = CustomerProfile.objects.filter(store=store, phone=phone).first()
        check('loyalty points earned on completion',
              profile is not None and profile.points > 0,
              str(profile.points if profile else None))
        check('loyalty ledger has earn entry',
              profile is not None and profile.entries.filter(kind='earn').exists())

        # ---------------- cancellation releases everything once ------------ #
        cancel_order, _ = create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 2}],
            order_type='pickup', payment_method='counter',
            customer_name='تست لغو', phone=phone,
            coupon_code=coupon.code, idempotency_key=key(),
        )
        ingredient.refresh_from_db()
        before_ingredient = ingredient.current_stock
        coupon.refresh_from_db()
        before_used = coupon.used_count
        # accepted -> cancelled is allowed by the lifecycle guard.
        set_order_status(cancel_order, 'accepted')
        set_order_status(cancel_order, 'cancelled')
        ingredient.refresh_from_db()
        coupon.refresh_from_db()
        check('ingredient restored on cancel', ingredient.current_stock == before_ingredient + 10,
              f'{before_ingredient} -> {ingredient.current_stock}')
        check('coupon slot released on cancel', coupon.used_count == before_used,
              f'{before_used} -> {coupon.used_count}')
        check('coupon row removed on cancel',
              not CouponUse.objects.filter(order=cancel_order).exists())

        # ---------------- public menu exposes the new options --------------- #
        client = Client()
        page = client.get(f'/m/{store.slug}/')
        html = page.content.decode()
        check('menu shows coupon field', 'id="coupon-code"' in html)
        check('menu shows delivery zone field', 'id="delivery-zone"' in html)
        check('menu loads bumped cart script', 'menu-cart.js?v=20261205g' in html)

        # HTTP order creation accepts both new fields.
        response = client.post(f'/m/{store.slug}/order/', data={
            'items': [{'product_id': product.pk, 'quantity': 1}],
            'order_type': 'delivery', 'payment_method': 'cod',
            'customer_name': 'تست HTTP', 'phone': '09130000088',
            'address': 'تهران', 'delivery_zone': str(zone.pk),
            'coupon_code': '', 'idempotency_key': key(),
        }, content_type='application/json')
        check('HTTP order accepts a delivery zone',
              response.status_code == 200 and response.json().get('ok'),
              str(response.status_code))

        # --------- duplicate-order regressions (gateway-start failure) ------ #
        # The order is committed BEFORE the gateway starts: a gateway hiccup
        # must come back as ok + warning (status page), never as an error —
        # otherwise the customer retries and a second order is created.
        with patch('apps.orders.views.start_online_payment',
                   side_effect=OrderError('درگاه پرداخت در دسترس نیست')):
            gw = client.post(f'/m/{store.slug}/order/', data={
                'items': [{'product_id': product.pk, 'quantity': 1}],
                'order_type': 'pickup', 'payment_method': 'online',
                'customer_name': 'تست درگاه', 'phone': '09130000099',
                'idempotency_key': key(),
            }, content_type='application/json')
        gw_data = gw.json()
        check('gateway failure still answers ok',
              gw.status_code == 200 and gw_data.get('ok'), str(gw.status_code))
        check('gateway failure carries a warning', bool(gw_data.get('warning')),
              str(gw_data))
        check('gateway failure sends no redirect_url', 'redirect_url' not in gw_data,
              str(gw_data))
        check('gateway failure keeps status_url', bool(gw_data.get('status_url')),
              str(gw_data))

        # --------- duplicate-order regressions (stable idempotency key) ----- #
        dup_key = key()
        first, first_created = create_order(
            store, items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='pickup', payment_method='online',
            customer_name='تست تکرار', phone=phone, idempotency_key=dup_key,
        )
        check('first online order created', first_created, str(first.pk))
        again, again_created = create_order(
            store, items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='pickup', payment_method='online',
            customer_name='تست تکرار', phone=phone, idempotency_key=dup_key,
        )
        check('retry with the same key reuses the order',
              (not again_created) and again.pk == first.pk,
              f'{again.pk} vs {first.pk}')
        set_order_status(first, Order.Status.CANCELLED)
        third, third_created = create_order(
            store, items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='pickup', payment_method='online',
            customer_name='تست تکرار', phone=phone, idempotency_key=dup_key,
        )
        check('cancelled order is never revived by a retry',
              third_created and third.pk != first.pk,
              f'{third.pk} vs {first.pk}')
        check('retry against a dead order gets a fresh key',
              third.idempotency_key != first.idempotency_key,
              third.idempotency_key)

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
