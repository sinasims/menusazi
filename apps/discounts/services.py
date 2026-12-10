"""Coupon validation and atomic consumption (PRD 15.2).

``validate_coupon`` is read-only; ``apply_coupon`` performs the actual
consumption inside a transaction with a row lock so two concurrent orders can
never spend the same last slot of a coupon.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Coupon, CouponUse


class CouponError(Exception):
    """A user-facing coupon problem; messages are in Persian."""


_ZERO = Decimal('0')
_HUNDRED = Decimal('100')
_UNIT = Decimal('1')


def _code(code):
    return str(code or '').strip()


def _amount(value):
    try:
        return Decimal(str(value if value is not None else _ZERO))
    except (TypeError, ValueError):
        return _ZERO


def _money(value):
    """Round to whole Toman, as all money fields have decimal_places=0."""
    return value.quantize(_UNIT, rounding=ROUND_HALF_UP)


def _eligible_total(coupon, store, lines):
    """Sum line totals that the coupon actually covers."""
    total = _ZERO
    for line in lines or []:
        product = line.get('product') if isinstance(line, dict) else None
        line_total = _amount(line.get('line_total')) if isinstance(line, dict) else _ZERO
        if product is None or line_total <= _ZERO:
            continue
        if store is not None and product.store_id != store.pk:
            continue
        if coupon.product_id and product.pk != coupon.product_id:
            continue
        # When both restrictions are set, a line must satisfy both.
        if coupon.category_id and product.category_id != coupon.category_id:
            continue
        total += line_total
    return total


def _validate_instance(coupon, store, items_amount, lines, phone):
    """All read-only checks against one (possibly row-locked) coupon."""
    if not coupon.is_active:
        raise CouponError('این کوپن غیرفعال است.')

    now = timezone.now()
    if coupon.starts_at and now < coupon.starts_at:
        raise CouponError('زمان استفاده از این کوپن فرا نرسیده است.')
    if coupon.ends_at and now > coupon.ends_at:
        raise CouponError('مهلت استفاده از این کوپن تمام شده است.')

    items_amount = _amount(items_amount)
    if coupon.min_order and items_amount < coupon.min_order:
        raise CouponError(
            f'حداقل مبلغ سفارش برای این کوپن {int(coupon.min_order):,} تومان است.'
        )

    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        raise CouponError('تعداد دفعات استفاده از این کوپن تمام شده است.')

    customer_phone = str(phone or '').strip()
    if coupon.per_customer_limit > 0 and customer_phone:
        used = CouponUse.objects.filter(coupon=coupon, phone=customer_phone).count()
        if used >= coupon.per_customer_limit:
            raise CouponError('شما به حداکثر تعداد مجاز استفاده از این کوپن رسیدهاید.')

    eligible = _eligible_total(coupon, store, lines)
    if eligible <= _ZERO:
        raise CouponError('این کوپن شامل اقلام سفارش شما نمیشود.')
    return eligible


def _discount(coupon, eligible, items_amount):
    if coupon.kind == Coupon.Kind.PERCENT:
        discount = eligible * _amount(coupon.value) / _HUNDRED
    else:
        discount = min(_amount(coupon.value), eligible, _amount(items_amount))
    if coupon.max_discount is not None:
        discount = min(discount, _amount(coupon.max_discount))
    discount = min(discount, _amount(items_amount))
    return max(_money(discount), _ZERO)


def validate_coupon(store, code, items_amount, lines, phone=''):
    """Resolve and check a coupon without modifying anything.

    ``lines`` are the same dictionaries produced by ``quote_order``:
    ``{'product': Product, 'quantity': int, 'line_total': Decimal}``.
    """
    normalized = _code(code)
    if not normalized:
        raise CouponError('لطفاً کد تخفیف را وارد کنید.')
    coupon = Coupon.objects.filter(store=store, code__iexact=normalized).first()
    if coupon is None:
        raise CouponError('کد تخفیف معتبر نیست.')
    _validate_instance(coupon, store, items_amount, lines, phone)
    return coupon


def preview_coupon(store, code, items_amount, lines, phone=''):
    """Read-only preview of the discount a coupon would apply.

    Returns ``(coupon, discount)`` without consuming a single slot, so the
    public menu can validate a code before the order is actually placed.
    """
    coupon = validate_coupon(store, code, items_amount, lines, phone)
    eligible = _eligible_total(coupon, store, lines)
    return coupon, _discount(coupon, eligible, items_amount)


def apply_coupon(store, code, items_amount, lines, phone=''):
    """Consume a coupon atomically and return ``(coupon, discount)``.

    A ``CouponUse`` is created immediately with the phone number; its ``order``
    FK is filled later by ``attach_order`` once the order has been saved.
    """
    normalized = _code(code)
    with transaction.atomic():
        coupon = validate_coupon(store, normalized, items_amount, lines, phone)
        # Re-lock the row inside the transaction and re-check both counters.
        coupon = Coupon.objects.select_for_update().get(pk=coupon.pk)
        eligible = _validate_instance(coupon, store, items_amount, lines, phone)
        discount = _discount(coupon, eligible, items_amount)
        if discount <= _ZERO:
            raise CouponError('مبلغ تخفیف این کوپن معتبر نیست.')

        Coupon.objects.filter(pk=coupon.pk).update(used_count=F('used_count') + 1)
        coupon.refresh_from_db(fields=['used_count'])
        # Expose the freshly created use to callers (e.g. create_order) without
        # changing the established ``(coupon, discount)`` return contract.
        coupon._last_use = CouponUse.objects.create(
            coupon=coupon,
            order=None,
            phone=str(phone or '').strip(),
            amount=discount,
        )
    return coupon, discount


def attach_order(coupon_use, order):
    """Link a saved (or just-created) coupon use to its order."""
    if coupon_use is None or order is None:
        return coupon_use
    coupon_use.order = order
    if not coupon_use.phone and getattr(order, 'phone', ''):
        coupon_use.phone = str(order.phone).strip()
    if coupon_use.pk:
        CouponUse.objects.filter(pk=coupon_use.pk).update(
            order=order, phone=coupon_use.phone,
        )
    return coupon_use


def release_coupon(use):
    """Undo a coupon use. Idempotent: returns False if it was already released.

    Cancelled orders are identified by the ``order`` FK; a detached/removed
    use is considered released and is not decremented twice.
    """
    if use is None or use.pk is None or use.order_id is None:
        return False
    with transaction.atomic():
        fresh = CouponUse.objects.select_for_update().filter(
            pk=use.pk, order__isnull=False,
        ).first()
        if fresh is None:
            return False
        # Guard with used_count__gt=0 so MySQL unsigned fields never underflow.
        Coupon.objects.filter(pk=fresh.coupon_id, used_count__gt=0).update(
            used_count=F('used_count') - 1,
        )
        fresh.order = None
        fresh.delete()
    use.order = None
    return True
