"""Stock operations for PRD §14.

Sign convention
---------------
``StockMovement.quantity`` always stores the *effective signed delta*:
positive means stock was added, negative means stock was removed.
:func:`record_movement` accepts signed or unsigned input and applies the
kind's rule:

* ``inbound``    -> ``+abs(quantity)``
* ``waste``      -> ``-abs(quantity)``
* ``usage``      -> ``-abs(quantity)`` (normally written by :func:`reserve_for_order`)
* ``adjustment`` -> the caller's sign is kept (positive adds, negative removes)

Order reservations use ``reference='order:<pk>'`` so a later cancellation can
reverse them exactly once. When a caller does not provide ``reference`` (or an
``order``/``order_id``) in the line dicts, a deterministic reference is derived
from the product/quantity pairs. Production callers should always pass the real
order reference in the lines before calling these functions.
"""
import hashlib
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F

from .models import Ingredient, RecipeItem, StockMovement

# Cancelled orders put their ingredients back as an inbound correction.
RESTORE_KIND = StockMovement.Kind.INBOUND


class InventoryError(Exception):
    """User-facing inventory error with a safe Persian message."""


def _as_decimal(value, label='مقدار'):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise InventoryError(f'{label} نامعتبر است.')
    if not amount.is_finite():
        raise InventoryError(f'{label} نامعتبر است.')
    return amount


def low_stock(store):
    """Active ingredients whose stock is at or below their alert threshold."""
    return Ingredient.objects.filter(
        store=store,
        is_active=True,
        current_stock__lte=F('min_stock'),
    ).order_by('name')


@transaction.atomic
def record_movement(store, ingredient, kind, quantity, note='', user=None):
    """Atomically adjust ``ingredient.current_stock`` and log the movement.

    See the module docstring for the sign rules. Negative resulting stock is
    rejected with :class:`InventoryError`.
    """
    if kind not in StockMovement.Kind.values:
        raise InventoryError('نوع حرکت موجودی نامعتبر است.')

    amount = _as_decimal(quantity)
    if kind == StockMovement.Kind.INBOUND:
        delta = abs(amount)
    elif kind in (StockMovement.Kind.USAGE, StockMovement.Kind.WASTE):
        delta = -abs(amount)
    else:  # adjustment — the caller's sign is authoritative
        delta = amount
    if delta == 0:
        raise InventoryError('مقدار حرکت موجودی نباید صفر باشد.')

    locked = Ingredient.objects.select_for_update().filter(
        store=store, pk=getattr(ingredient, 'pk', ingredient),
    ).first()
    if locked is None:
        raise InventoryError('ماده اولیه یافت نشد.')

    new_stock = locked.current_stock + delta
    if new_stock < 0:
        raise InventoryError(
            f'موجودی «{locked.name}» کافی نیست '
            f'(موجود: {locked.current_stock} {locked.unit}).'
        )
    locked.current_stock = new_stock
    locked.save(update_fields=['current_stock', 'updated_at'])

    actor = user if user is not None and getattr(user, 'is_authenticated', True) else None
    return StockMovement.objects.create(
        store=store,
        ingredient=locked,
        kind=kind,
        quantity=delta,
        note=(note or '')[:1000],
        created_by=actor,
    )


def _reference_for_lines(store, lines):
    """Resolve the shared reference used by reservation and restoration."""
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        order = line.get('order')
        if order is not None and getattr(order, 'pk', None):
            return f'order:{order.pk}'
        raw = line.get('order_id') or line.get('order_pk') or line.get('reference')
        if raw not in (None, ''):
            text = str(raw).strip()
            if text:
                if text.startswith(('order:', 'restore:')):
                    return text
                return f'order:{text}'

    # Fallback for callers that do not carry an order (e.g. direct service
    # tests). The same lines always resolve to the same reference.
    parts = []
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        product = line.get('product')
        pid = getattr(product, 'pk', None) or line.get('product_id') or ''
        try:
            qty = int(line.get('quantity') or 0)
        except (TypeError, ValueError):
            qty = 0
        parts.append(f'{pid}x{qty}')
    parts.sort()
    seed = f'store:{store.pk}|' + '|'.join(parts)
    digest = hashlib.sha1(seed.encode('utf-8')).hexdigest()[:12]
    return f'order:auto-{digest}'


def _actor_for_lines(lines):
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        user = line.get('user') or line.get('created_by')
        if user is not None and getattr(user, 'is_authenticated', True):
            return user
    return None


def _line_quantity(line):
    try:
        qty = int(line.get('quantity') or 0)
    except (TypeError, ValueError):
        raise InventoryError('تعداد محصول در سفارش نامعتبر است.')
    if qty < 0:
        raise InventoryError('تعداد محصول نمیتواند منفی باشد.')
    return qty


@transaction.atomic
def reserve_for_order(store, lines):
    """Deduct recipe ingredients for an order's lines.

    ``lines`` are the dicts produced by ``apps.orders.services.quote_cart``:
    ``{'product': Product, 'quantity': int, 'line_total': Decimal, ...}``.
    A product without ``RecipeItem`` rows is ignored (its own ``Product.stock``
    logic, if any, remains the responsibility of the orders app).

    Returns the sorted list of affected ingredient ids.
    """
    reference = _reference_for_lines(store, lines)
    actor = _actor_for_lines(lines)

    totals = {}
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        product = line.get('product')
        pid = getattr(product, 'pk', None) or line.get('product_id')
        if pid is None:
            continue
        qty = _line_quantity(line)
        if qty:
            pid = int(pid)
            totals[pid] = totals.get(pid, 0) + qty
    if not totals:
        return []

    items = list(
        RecipeItem.objects.filter(
            product_id__in=totals, product__store=store, ingredient__store=store,
        ).select_related('ingredient', 'product')
    )
    if not items:
        return []

    needed = {}
    for item in items:
        amount = _as_decimal(item.quantity, 'مقدار دستور پخت') * Decimal(totals[item.product_id])
        if amount > 0:
            needed[item.ingredient_id] = needed.get(item.ingredient_id, Decimal('0')) + amount
    if not needed:
        return []

    # Deterministic lock order avoids deadlocks when two orders share inputs.
    locked = {
        obj.pk: obj for obj in Ingredient.objects.select_for_update()
        .filter(store=store, pk__in=needed).order_by('pk')
    }
    for ingredient_id, amount in needed.items():
        ingredient = locked.get(ingredient_id)
        if ingredient is None:
            raise InventoryError('یکی از مواد اولیه دستور پخت یافت نشد.')
        if ingredient.current_stock < amount:
            raise InventoryError(
                f'موجودی «{ingredient.name}» کافی نیست؛ '
                f'نیاز: {amount} {ingredient.unit}، موجود: '
                f'{ingredient.current_stock} {ingredient.unit}.'
            )

    for ingredient_id, amount in needed.items():
        ingredient = locked[ingredient_id]
        ingredient.current_stock -= amount
        ingredient.save(update_fields=['current_stock', 'updated_at'])

    StockMovement.objects.bulk_create([
        StockMovement(
            store=store,
            ingredient_id=ingredient_id,
            kind=StockMovement.Kind.USAGE,
            quantity=-amount,
            note=f'مصرف سفارش {reference}',
            reference=reference,
            created_by=actor,
        )
        for ingredient_id, amount in needed.items()
    ])
    return sorted(needed)


@transaction.atomic
def restore_for_order(store, lines):
    """Reverse a prior :func:`reserve_for_order` at most once.

    The amount to return is read from the existing ``usage`` movements that
    carry the same ``reference`` — not from the supplied lines. A restoration
    is skipped when an ``inbound`` movement with that reference already exists,
    so repeated cancellation paths are harmless.

    Returns the list of restored ingredient ids (empty when nothing changed).
    """
    reference = _reference_for_lines(store, lines)
    actor = _actor_for_lines(lines)

    # Lock the usage rows first: a concurrent second call waits here, then
    # observes the restoration row written by the first call below.
    usage_rows = list(
        StockMovement.objects.select_for_update()
        .filter(
            store=store,
            reference=reference,
            kind=StockMovement.Kind.USAGE,
            ingredient__isnull=False,
        )
        .values_list('ingredient_id', 'quantity')
    )
    if not usage_rows:
        return []

    deducted = {}
    for ingredient_id, quantity in usage_rows:
        deducted[ingredient_id] = deducted.get(ingredient_id, Decimal('0')) + abs(quantity)

    if StockMovement.objects.filter(
        store=store, reference=reference, kind=RESTORE_KIND,
    ).exists():
        return []

    locked = {
        obj.pk: obj for obj in Ingredient.objects.select_for_update()
        .filter(store=store, pk__in=deducted).order_by('pk')
    }
    restored = []
    for ingredient_id in sorted(deducted):
        ingredient = locked.get(ingredient_id)
        if ingredient is None:
            continue
        amount = deducted[ingredient_id]
        if amount <= 0:
            continue
        ingredient.current_stock += amount
        ingredient.save(update_fields=['current_stock', 'updated_at'])
        StockMovement.objects.create(
            store=store,
            ingredient=ingredient,
            kind=RESTORE_KIND,
            quantity=amount,
            note=f'بازگشت موجودی سفارش {reference}',
            reference=reference,
            created_by=actor,
        )
        restored.append(ingredient_id)
    return restored


def needs_restore(order):
    """True when an order has usage movements but no restoration yet."""
    reference = f'order:{order.pk}'
    used = StockMovement.objects.filter(
        store_id=order.store_id, reference=reference, kind=StockMovement.Kind.USAGE,
    ).exists()
    if not used:
        return False
    return not StockMovement.objects.filter(
        store_id=order.store_id, reference=reference, kind=RESTORE_KIND,
    ).exists()
