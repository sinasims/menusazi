"""PRD 15 coupon checks. Everything runs in one transaction and rolls back.

Usage: .venv\\Scripts\\python.exe scripts\\discounts_test.py
"""
import os
import sys
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.core.exceptions import ValidationError  # noqa: E402
from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.discounts.models import Coupon, CouponUse  # noqa: E402
from apps.discounts.services import (  # noqa: E402
    CouponError,
    apply_coupon,
    attach_order,
    release_coupon,
    validate_coupon,
)
from apps.orders.models import Order  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


def make_coupon(store, code, **kwargs):
    defaults = {
        'kind': Coupon.Kind.AMOUNT,
        'value': Decimal('20000'),
        'is_active': True,
    }
    defaults.update(kwargs)
    return Coupon.objects.create(store=store, code=code, **defaults)


def must_fail(label, fn, fragment):
    try:
        fn()
    except CouponError as exc:
        check(label, fragment in str(exc), str(exc))
        return
    check(label, False, 'expected CouponError')


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        product = Product.objects.filter(store=store).first()
        other_product = Product.objects.create(
            store=store, name=f'کوپن تست {uuid4().hex[:6]}', price=Decimal('10000'),
        )
        lines = [{'product': product, 'quantity': 2, 'line_total': Decimal('200000')}]
        phone = '09120000099'
        stamp = uuid4().hex[:8].upper()

        # ---------------------------------------------------------------- #
        # 1. Model-level validation.
        # ---------------------------------------------------------------- #
        bad = Coupon(
            store=store, code=f'BAD-{stamp}', kind=Coupon.Kind.PERCENT,
            value=Decimal('120'), starts_at=timezone.now(),
            ends_at=timezone.now() - timedelta(hours=1),
        )
        try:
            bad.full_clean()
            invalid_rejected = False
        except ValidationError:
            invalid_rejected = True
        check('model clean rejects percent > 100 / bad dates', invalid_rejected)

        # ---------------------------------------------------------------- #
        # 2. Percent coupon with a discount cap.
        # ---------------------------------------------------------------- #
        percent = make_coupon(
            store, f'PCT-{stamp}', kind=Coupon.Kind.PERCENT, value=Decimal('10'),
            min_order=Decimal('100000'), max_discount=Decimal('15000'),
        )
        before = percent.used_count
        validate_coupon(store, percent.code, Decimal('200000'), lines, phone)
        percent.refresh_from_db()
        check('validate_coupon does not consume a slot', percent.used_count == before)
        coupon, discount = apply_coupon(store, percent.code, Decimal('200000'), lines, phone)
        check('percent discount capped by max_discount', discount == Decimal('15000'), str(discount))
        coupon.refresh_from_db()
        check('used_count incremented exactly once', coupon.used_count == 1, str(coupon.used_count))
        use = coupon.uses.latest('pk')
        check('usage stores phone before an order exists', use.phone == phone and use.order_id is None)
        check('usage stores the granted amount', use.amount == discount)

        must_fail(
            'min_order is enforced',
            lambda: apply_coupon(
                store, percent.code, Decimal('90000'), lines, phone,
            ),
            'حداقل مبلغ',
        )
        coupon.refresh_from_db()
        check('failed apply leaves used_count untouched', coupon.used_count == 1)

        # ---------------------------------------------------------------- #
        # 3. Fixed amount coupon: capped by max_discount and items_amount.
        # ---------------------------------------------------------------- #
        capped = make_coupon(
            store, f'CAP-{stamp}', value=Decimal('50000'),
            max_discount=Decimal('12000'),
        )
        _, discount = apply_coupon(store, capped.code, Decimal('200000'), lines, phone)
        check('amount discount capped by max_discount', discount == Decimal('12000'), str(discount))

        uncapped = make_coupon(store, f'AMT-{stamp}', value=Decimal('50000'))
        _, discount = apply_coupon(store, uncapped.code, Decimal('30000'), lines, phone)
        check('amount discount capped by items_amount', discount == Decimal('30000'), str(discount))

        # ---------------------------------------------------------------- #
        # 4. Eligibility, activity window and wrong code.
        # ---------------------------------------------------------------- #
        scoped = make_coupon(store, f'SCP-{stamp}', product=other_product)
        must_fail(
            'product restriction is enforced',
            lambda: apply_coupon(store, scoped.code, Decimal('200000'), lines, phone),
            'شامل اقلام',
        )
        inactive = make_coupon(store, f'OFF-{stamp}', is_active=False)
        must_fail(
            'inactive coupon is rejected',
            lambda: apply_coupon(store, inactive.code, Decimal('200000'), lines, phone),
            'غیرفعال',
        )
        expired = make_coupon(
            store, f'EXP-{stamp}', ends_at=timezone.now() - timedelta(minutes=5),
        )
        must_fail(
            'expired coupon is rejected',
            lambda: apply_coupon(store, expired.code, Decimal('200000'), lines, phone),
            'تمام شده',
        )
        must_fail(
            'wrong code has a Persian error',
            lambda: apply_coupon(store, f'NOPE-{stamp}', Decimal('200000'), lines, phone),
            'کد تخفیف معتبر نیست',
        )

        # ---------------------------------------------------------------- #
        # 5. Global and per-customer limits (no oversubscription).
        # ---------------------------------------------------------------- #
        limited = make_coupon(store, f'LIM-{stamp}', usage_limit=1)
        apply_coupon(store, limited.code, Decimal('200000'), lines, phone)
        must_fail(
            'usage_limit blocks the second use',
            lambda: apply_coupon(store, limited.code, Decimal('200000'), lines, phone),
            'تمام شده',
        )
        limited.refresh_from_db()
        check('usage_limit keeps used_count at the limit', limited.used_count == 1)
        check('usage_limit keeps exactly one CouponUse', limited.uses.count() == 1)

        personal = make_coupon(store, f'PER-{stamp}', per_customer_limit=1, usage_limit=3)
        apply_coupon(store, personal.code, Decimal('200000'), lines, phone)
        must_fail(
            'per_customer_limit blocks the same phone',
            lambda: apply_coupon(store, personal.code, Decimal('200000'), lines, phone),
            'حداکثر تعداد مجاز',
        )
        apply_coupon(store, personal.code, Decimal('200000'), lines, '09120000100')
        personal.refresh_from_db()
        check('other customer may still use the coupon', personal.used_count == 2)

        # ---------------------------------------------------------------- #
        # 6. Attaching an order and releasing the coupon exactly once.
        # ---------------------------------------------------------------- #
        order = Order.objects.create(
            store=store,
            order_no=f'CPN{stamp}'[:24],
            idempotency_key=f'coupon-test-{stamp}',
            order_type=Order.OrderType.PICKUP,
            customer_name='تست کوپن',
            phone=phone,
            items_amount=Decimal('200000'),
            discount_amount=Decimal('15000'),
            total_amount=Decimal('185000'),
            payment_method=Order.PaymentMethod.COD,
        )
        released_use = coupon.uses.latest('pk')
        use_pk = released_use.pk
        attach_order(released_use, order)
        released_use.refresh_from_db()
        check('attach_order links the saved coupon use', released_use.order_id == order.pk)

        check('release_coupon reports success', release_coupon(released_use) is True)
        coupon.refresh_from_db()
        check('release_coupon restores used_count', coupon.used_count == 0)
        check('release_coupon removes the usage row', not CouponUse.objects.filter(pk=use_pk).exists())
        check('second release is idempotent', release_coupon(released_use) is False)
        coupon.refresh_from_db()
        check('idempotent release does not decrement twice', coupon.used_count == 0)

        # Blank-phone uses get the order phone when attached.
        anonymous = make_coupon(store, f'ANO-{stamp}')
        _, _ = apply_coupon(store, anonymous.code, Decimal('200000'), lines, '')
        blank_use = anonymous.uses.latest('pk')
        attach_order(blank_use, order)
        blank_use.refresh_from_db()
        check('attach_order fills a missing phone', blank_use.phone == phone)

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
