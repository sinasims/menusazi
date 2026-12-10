"""Server-side order pricing, creation and payment verification (PRD 10–12)."""
import logging
import random
import string
import uuid
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from apps.audit.services import log_action
from apps.catalog.models import ModifierOption, Product, ProductVariant
from apps.notifications.services import (
    queue_order_notifications,
    queue_order_status_notifications,
)
from apps.subscriptions.services import subscription_is_active
from apps.tenants.models import Store

from .gateway import StoreZarinPalClient
from .models import Order, OrderItem, OrderPayment, Reservation, StoreOrderSettings
from .notifications import publish_order_event, publish_reservation_event

logger = logging.getLogger('apps.orders')

MAX_LINES = 30
MAX_QTY = 50

# PRD 10.1 — the panel may only move an order along this lifecycle.
# An unpaid order is still a real order: the panel can accept or reject it
# without waiting for the gateway (order status stays separate from payment).
ALLOWED_TRANSITIONS = {
    Order.Status.PENDING_PAYMENT: {
        Order.Status.AWAITING_ACCEPTANCE, Order.Status.ACCEPTED,
        Order.Status.REJECTED, Order.Status.CANCELLED,
    },
    Order.Status.AWAITING_ACCEPTANCE: {
        Order.Status.ACCEPTED, Order.Status.REJECTED, Order.Status.CANCELLED,
    },
    Order.Status.ACCEPTED: {
        Order.Status.PREPARING, Order.Status.REJECTED, Order.Status.CANCELLED,
    },
    Order.Status.PREPARING: {
        Order.Status.READY, Order.Status.CANCELLED,
    },
    Order.Status.READY: {
        Order.Status.COMPLETED, Order.Status.CANCELLED,
    },
    Order.Status.COMPLETED: {Order.Status.REFUNDED},
    Order.Status.REJECTED: set(),
    Order.Status.CANCELLED: set(),
    Order.Status.REFUNDED: set(),
}

# Payment status is a separate axis (PRD 10.1). Refunds stay terminal here;
# the actual gateway refund, when available, is handled by the payment flow.
PAYMENT_STATUS_TRANSITIONS = {
    Order.PaymentStatus.UNPAID: {Order.PaymentStatus.PAID},
    Order.PaymentStatus.PAID: {
        Order.PaymentStatus.UNPAID, Order.PaymentStatus.REFUNDED,
    },
    Order.PaymentStatus.REFUNDED: set(),
}

# PRD 11.3 — a reservation may only move forward; cancelling is terminal.
RESERVATION_STATUS_TRANSITIONS = {
    Reservation.Status.PENDING: {
        Reservation.Status.CONFIRMED, Reservation.Status.CANCELLED,
    },
    Reservation.Status.CONFIRMED: {Reservation.Status.CANCELLED},
    Reservation.Status.CANCELLED: set(),
}


class OrderError(Exception):
    """User-facing order error with a safe Persian message."""


def get_settings(store):
    return StoreOrderSettings.get_for_store(store)


def available_payment_methods(store):
    cfg = get_settings(store)
    return [
        method for method in Order.PaymentMethod.values
        if cfg.method_enabled(method)
    ]


def available_order_types(store):
    cfg = get_settings(store)
    return [kind for kind in Order.OrderType.values if cfg.type_enabled(kind)]


def _to_int(value, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise OrderError(f'{field} نامعتبر است.')


def quote_cart(store, raw_items):
    """Validate cart lines and compute all amounts on the server.

    ``raw_items`` is a list of ``{'product_id', 'quantity', 'variant_id'?,
    'option_ids'?}`` dictionaries. Client-supplied prices are ignored.
    """
    if not isinstance(raw_items, list) or not raw_items:
        raise OrderError('سبد خرید خالی است.')
    if len(raw_items) > MAX_LINES:
        raise OrderError(f'حداکثر {MAX_LINES} آیتم می‌توانید سفارش دهید.')

    # Collapse duplicate product+variant+options lines into one.
    merged = {}
    order = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise OrderError('اطلاعات آیتم سفارش نامعتبر است.')
        pid = _to_int(raw.get('product_id'), 'شناسه محصول')
        qty = _to_int(raw.get('quantity'), 'تعداد')
        if qty < 1 or qty > MAX_QTY:
            raise OrderError(f'تعداد هر آیتم باید بین ۱ و {MAX_QTY} باشد.')
        variant_id = raw.get('variant_id') or None
        variant_id = _to_int(variant_id, 'شناسه تنوع') if variant_id else None
        options = raw.get('option_ids') or []
        if not isinstance(options, list):
            raise OrderError('افزودنیها نامعتبراند.')
        option_ids = sorted({_to_int(x, 'شناسه افزودنی') for x in options})

        key = (pid, variant_id, tuple(option_ids))
        if key in merged:
            merged[key]['quantity'] += qty
            if merged[key]['quantity'] > MAX_QTY:
                raise OrderError(f'تعداد هر آیتم باید حداکثر {MAX_QTY} باشد.')
        else:
            entry = {
                'product_id': pid, 'quantity': qty,
                'variant_id': variant_id, 'option_ids': option_ids,
            }
            merged[key] = entry
            order.append(key)

    pids = {e['product_id'] for e in merged.values()}
    products = {
        p.pk: p for p in Product.objects.filter(
            store=store, pk__in=pids, is_published=True,
        ).prefetch_related('modifier_groups__options')
    }
    if len(products) != len(pids):
        raise OrderError('یکی از محصولات سفارش موجود نیست یا منتشر نشده است.')

    # Stock check across all lines of the same product.
    totals = {}
    for entry in merged.values():
        totals[entry['product_id']] = totals.get(entry['product_id'], 0) + entry['quantity']
    for pid, qty in totals.items():
        stock = products[pid].stock
        if stock is not None and qty > stock:
            raise OrderError(f'موجودی «{products[pid].name}» کافی نیست.')

    variant_ids = {e['variant_id'] for e in merged.values() if e['variant_id']}
    variants = {}
    if variant_ids:
        variants = {
            v.pk: v for v in ProductVariant.objects.filter(
                store=store, pk__in=variant_ids, is_active=True,
            )
        }
        if len(variants) != len(variant_ids):
            raise OrderError('یکی از تنوعهای انتخابشده معتبر نیست.')

    option_ids = {oid for e in merged.values() for oid in e['option_ids']}
    options = {}
    if option_ids:
        options = {
            o.pk: o for o in ModifierOption.objects.filter(
                pk__in=option_ids, is_active=True,
                group__is_active=True, group__products__store=store,
            ).select_related('group').distinct()
        }
        if len(options) != len(option_ids):
            raise OrderError('یکی از افزودنیهای انتخابشده معتبر نیست.')

    lines = []
    items_amount = Decimal('0')
    for key in order:
        entry = merged[key]
        product = products[entry['product_id']]
        unit = Decimal(product.effective_price)
        snapshot = []

        variant = variants.get(entry['variant_id'])
        if variant:
            if variant.product_id != product.pk:
                raise OrderError('تنوع انتخابشده به این محصول تعلق ندارد.')
            unit += Decimal(variant.price_delta)
            snapshot.append({
                'kind': 'variant', 'group': 'تنوع', 'name': variant.name,
                'price_delta': int(variant.price_delta),
            })

        by_group = {}
        for oid in entry['option_ids']:
            option = options[oid]
            if not product.modifier_groups.filter(pk=option.group_id, is_active=True).exists():
                raise OrderError('افزودنی انتخابشده به این محصول تعلق ندارد.')
            by_group.setdefault(option.group_id, []).append(option)
            unit += Decimal(option.price_delta)
            snapshot.append({
                'kind': 'modifier', 'group': option.group.name, 'name': option.name,
                'price_delta': int(option.price_delta),
            })

        for group in product.modifier_groups.filter(is_active=True):
            chosen = by_group.get(group.pk, [])
            limit = group.max_select or 1
            if len(chosen) > limit:
                raise OrderError(f'برای «{group.name}» حداکثر {limit} گزینه می‌توانید انتخاب کنید.')
            if group.required and len(chosen) < max(1, group.min_select):
                raise OrderError(f'انتخاب گزینه‌ای برای «{group.name}» الزامی است.')
            if not group.required and group.min_select and len(chosen) < group.min_select:
                raise OrderError(f'باید حداقل {group.min_select} گزینه از «{group.name}» انتخاب کنید.')

        if unit <= 0:
            raise OrderError('قیمت محصول معتبر نیست.')
        qty = entry['quantity']
        line_total = unit * qty
        items_amount += line_total
        lines.append({
            'product': product,
            'product_name': product.name,
            'unit_price': unit,
            'quantity': qty,
            'options': snapshot,
            'line_total': line_total,
        })

    cfg = get_settings(store)
    return {'lines': lines, 'items_amount': items_amount, 'settings': cfg}


def _new_order_no(store):
    for _ in range(10):
        stamp = timezone.now().strftime('%y%m%d%H%M%S')
        suffix = ''.join(random.choice(string.digits) for _ in range(3))
        number = f'{stamp}{suffix}'
        if not Order.objects.filter(store=store, order_no=number).exists():
            return number
    raise OrderError('شماره سفارش ایجاد نشد؛ لطفاً دوباره تلاش کنید.')


def _reserve_stock(store, lines):
    """Lock the affected product rows, re-check and deduct stock atomically."""
    totals = {}
    for line in lines:
        pid = line['product'].pk
        totals[pid] = totals.get(pid, 0) + line['quantity']
    locked = {
        p.pk: p for p in Product.objects.select_for_update()
        .filter(store=store, pk__in=totals)
    }
    for pid, needed in totals.items():
        product = locked[pid]
        if product.stock is None:
            continue
        if product.stock < needed:
            raise OrderError(f'موجودی «{product.name}» کافی نیست.')
        product.stock -= needed
        product.save(update_fields=['stock', 'updated_at'])


def _inventory_lines(order):
    """Rebuild quote-style lines for an existing order (recipe/rollback use)."""
    return [
        {
            'product': item.product,
            'product_id': item.product_id,
            'quantity': item.quantity,
            'line_total': item.line_total,
            'order': order,
        }
        for item in order.items.select_related('product')
    ]


def restore_order_stock(order) -> bool:
    """Give reserved stock back once — safe to call from any cancel path.

    Product stock, recipe ingredients and a consumed coupon are all released
    under the same ``stock_restored`` guard, so repeated cancel/refund paths
    can never double-refund any of them.
    """
    with transaction.atomic():
        fresh = Order.objects.select_for_update().get(pk=order.pk)
        if fresh.stock_restored:
            return False
        totals = {}
        for item in fresh.items.select_related('product'):
            if item.product_id and item.product.stock is not None:
                totals[item.product_id] = totals.get(item.product_id, 0) + item.quantity
        if totals:
            for pid, amount in totals.items():
                Product.objects.filter(pk=pid, stock__isnull=False).update(
                    stock=F('stock') + amount, updated_at=timezone.now(),
                )

        # PRD 14 — put recipe ingredients back using the same order reference.
        try:
            from apps.inventory.services import restore_for_order

            restore_for_order(fresh.store, _inventory_lines(fresh))
        except Exception:
            logger.exception('Ingredient restore failed for order %s', fresh.pk)

        # PRD 15 — release the coupon slot so the customer can retry.
        try:
            from apps.discounts.models import CouponUse
            from apps.discounts.services import release_coupon

            for use in CouponUse.objects.filter(order=fresh).select_related('coupon'):
                release_coupon(use)
        except Exception:
            logger.exception('Coupon release failed for order %s', fresh.pk)

        fresh.stock_restored = True
        fresh.save(update_fields=['stock_restored', 'updated_at'])
        return True


def _commit_order_coupon(order):
    """Reserve the coupon of an accepted order (PRD 15.3 timing).

    A coupon is only consumed once the order reached ``ACCEPTED`` — either the
    store panel accepted it, or an online payment was verified (which implies
    acceptance). Rejected/cancelled orders simply never reach this point, so
    their coupon slot stays available for a retry.
    """
    code = (order.coupon_code or '').strip()
    if not code:
        return
    try:
        from apps.discounts.services import apply_coupon

        lines = [
            {
                'product': item.product,
                'product_id': item.product_id,
                'quantity': item.quantity,
                'line_total': item.line_total,
                'options': item.options or [],
            }
            for item in order.items.select_related('product')
        ]
        coupon, discount = apply_coupon(
            order.store, code, order.items_amount, lines, order.phone,
        )
        order.discount_amount = discount
        order.total_amount = max(Decimal('0'), order.items_amount + order.delivery_fee - discount)
        coupon_use = getattr(coupon, '_last_use', None)
        if coupon_use is not None:
            from apps.discounts.services import attach_order

            attach_order(coupon_use, order)
    except Exception:
        logger.exception('Coupon commit failed for order %s', order.pk)


@transaction.atomic
def create_order(store, *, items, order_type, payment_method, customer_name, phone,
                 address='', table=None, note='', idempotency_key='',
                 coupon_code='', delivery_zone=None):
    """Create an order atomically after full server-side validation.

    ``coupon_code`` and ``delivery_zone`` are validated here (never trusted
    from the browser); the final price is always computed on the server.
    """
    if store.status != Store.Status.ACTIVE:
        raise OrderError('این فروشگاه در حال حاضر سفارش نمیپذیرد.')
    if not subscription_is_active(store):
        raise OrderError('اشتراک این فروشگاه فعال نیست؛ سفارشگیری متوقف شده است.')

    cfg = get_settings(store)
    if order_type not in Order.OrderType.values or not cfg.type_enabled(order_type):
        raise OrderError('روش سفارش انتخابشده توسط فروشگاه فعال نیست.')
    if payment_method not in Order.PaymentMethod.values or not cfg.method_enabled(payment_method):
        raise OrderError('روش پرداخت انتخابشده توسط فروشگاه فعال نیست.')

    customer_name = (customer_name or '').strip()
    phone = (phone or '').strip()
    if not customer_name:
        raise OrderError('نام مشتری الزامی است.')
    if len(phone) < 8:
        raise OrderError('شماره موبایل معتبر وارد کنید.')

    address = (address or '').strip()
    if order_type == Order.OrderType.DELIVERY and not address:
        raise OrderError('برای ارسال، آدرس تحویل الزامی است.')
    if table is not None and table.store_id != store.pk:
        raise OrderError('میز انتخابشده به این فروشگاه تعلق ندارد.')
    if order_type == Order.OrderType.TABLE and table is None:
        raise OrderError('برای سفارش روی میز، میز مشخص نشده است.')
    if order_type == Order.OrderType.TABLE and payment_method == Order.PaymentMethod.COD:
        raise OrderError('پرداخت درب منزل برای سفارش روی میز در دسترس نیست.')
    if order_type == Order.OrderType.PICKUP and payment_method == Order.PaymentMethod.COD:
        raise OrderError('پرداخت درب منزل برای بیرونبر / تحویل حضوری در دسترس نیست.')
    if order_type == Order.OrderType.DELIVERY and payment_method == Order.PaymentMethod.COUNTER:
        raise OrderError('پرداخت در محل برای ارسال به آدرس در دسترس نیست.')

    # Always store a key — MariaDB has no partial indexes, so the unique
    # constraint must cover every row (auto-generated when the client omits it).
    idempotency_key = (idempotency_key or '').strip()[:100] or f'auto-{uuid.uuid4().hex}'
    existing = Order.objects.filter(store=store, idempotency_key=idempotency_key).first()
    if existing:
        if existing.status in (Order.Status.PENDING_PAYMENT, Order.Status.AWAITING_ACCEPTANCE):
            return existing, False
        # The matched order is finished (paid/cancelled/rejected): a retry must
        # become a NEW order — never revive a dead one (the customer could
        # otherwise pay for a cancelled order). Walk to the next free key so
        # the unique constraint holds and repeated retries still converge.
        base = idempotency_key[:90]
        for n in range(2, 1000):
            candidate = f'{base}~{n}'
            other = Order.objects.filter(store=store, idempotency_key=candidate).first()
            if other is None:
                idempotency_key = candidate
                break
            if other.status in (Order.Status.PENDING_PAYMENT, Order.Status.AWAITING_ACCEPTANCE):
                return other, False
        else:
            idempotency_key = f'{base}~{uuid.uuid4().hex[:8]}'

    quote = quote_cart(store, items)
    lines = quote['lines']
    items_amount = quote['items_amount']

    # PRD 13 — optional per-zone delivery pricing, always server-side.
    zone = None
    delivery_fee = Decimal('0')
    if order_type == Order.OrderType.DELIVERY:
        try:
            from apps.delivery.services import DeliveryError, zone_fee_for

            zone = delivery_zone
            delivery_fee = zone_fee_for(store, items_amount, zone=zone)
            zone = getattr(zone, 'pk', zone) or None
        except DeliveryError as exc:
            raise OrderError(str(exc)) from exc

    # PRD 15 — validate the coupon but only *reserve* it later, once the order
    # is actually accepted (or its online payment got verified, which implies
    # acceptance). The browser never sets the amount; the server always does.
    discount = Decimal('0')
    coupon_code = (coupon_code or '').strip()
    coupon = None
    if coupon_code:
        try:
            from apps.discounts.services import CouponError, preview_coupon

            coupon, discount = preview_coupon(store, coupon_code, items_amount, lines, phone)
        except CouponError as exc:
            raise OrderError(str(exc)) from exc

    total = max(Decimal('0'), items_amount + delivery_fee - discount)
    if cfg.min_order_amount and items_amount < Decimal(cfg.min_order_amount):
        raise OrderError(f'حداقل مبلغ سفارش {int(cfg.min_order_amount):,} تومان است.')

    is_online = payment_method == Order.PaymentMethod.ONLINE
    order = Order(
        store=store,
        order_no=_new_order_no(store),
        order_type=order_type,
        table=table,
        customer_name=customer_name,
        phone=phone,
        address=address,
        note=(note or '').strip()[:1000],
        items_amount=items_amount,
        discount_amount=discount,
        delivery_fee=delivery_fee,
        total_amount=total,
        payment_method=payment_method,
        payment_status=Order.PaymentStatus.UNPAID,
        status=(Order.Status.PENDING_PAYMENT if is_online
                else Order.Status.AWAITING_ACCEPTANCE),
        idempotency_key=idempotency_key,
        coupon_code=coupon.code if coupon else '',
    )
    order.append_history(order.status, 'ثبت سفارش توسط مشتری')
    try:
        order.save()
    except IntegrityError:
        if idempotency_key:
            existing = Order.objects.filter(store=store, idempotency_key=idempotency_key).first()
            if existing:
                return existing, False
        raise OrderError('خطایی در ثبت سفارش رخ داد؛ لطفاً دوباره تلاش کنید.')

    OrderItem.objects.bulk_create([
        OrderItem(
            order=order,
            product=line['product'],
            product_name=line['product_name'],
            unit_price=line['unit_price'],
            quantity=line['quantity'],
            options=line['options'],
            line_total=line['line_total'],
        )
        for line in lines
    ])
    _reserve_stock(store, lines)

    # PRD 14 — deduct recipe ingredients in the same transaction. A shortage
    # rolls the whole order back, including product stock and the coupon slot.
    try:
        from apps.inventory.services import InventoryError, reserve_for_order

        inventory_lines = [
            {**line, 'order': order} for line in lines
        ]
        reserve_for_order(store, inventory_lines)
    except InventoryError as exc:
        raise OrderError(str(exc)) from exc

    # PRD 13 — every delivery order gets a trackable assignment row.
    if order_type == Order.OrderType.DELIVERY:
        try:
            from apps.delivery.services import ensure_delivery

            delivery = ensure_delivery(order)
            if zone:
                delivery.zone_id = zone
                delivery.save(update_fields=['zone', 'updated_at'])
        except Exception:
            logger.exception('Delivery row could not be prepared for order %s', order.pk)

    OrderPayment.objects.create(order=order, amount=total)
    log_action(
        action='order.created', store=store, object_type='Order', object_id=order.pk,
        data={
            'number': order.order_no, 'total': str(total), 'method': payment_method,
            'discount': str(discount), 'zone': zone,
        },
    )
    publish_order_event(store, 'order.created', order)
    queue_order_notifications(order)
    return order, True


def start_online_payment(order, request):
    """Create a ZarinPal authority and return the hosted payment URL."""
    if order.payment_method != Order.PaymentMethod.ONLINE:
        raise OrderError('این سفارش نیاز به پرداخت آنلاین ندارد.')
    if order.payment_status == Order.PaymentStatus.PAID:
        raise OrderError('این سفارش قبلاً پرداخت شده است.')

    # Never issue a second authority while the first one may still have been
    # paid (e.g. the callback was lost). Re-open the original gateway URL.
    existing = getattr(order, 'payment', None)
    if existing and existing.authority and existing.status in (
        OrderPayment.Status.PENDING,
        OrderPayment.Status.UNKNOWN,
    ):
        return StoreZarinPalClient(order.store).start_url(existing.authority)

    client = StoreZarinPalClient(order.store)
    callback = request.build_absolute_uri(reverse(
        'orders_pay_callback', kwargs={'slug': order.store.slug, 'token': order.token},
    ))
    try:
        result = client.request_payment(
            amount=int(order.total_amount),
            callback_url=callback,
            description=f'سفارش {order.display_number} — {order.store.name}',
            mobile=order.phone,
            order_id=order.order_no,
        )
    except Exception as exc:
        logger.warning('Order payment request failed for %s: %s', order.pk, exc)
        raise OrderError(str(exc) if getattr(exc, 'code', None) else
                         'ارتباط با درگاه پرداخت برقرار نشد؛ لطفاً دوباره تلاش کنید.')

    with transaction.atomic():
        payment = OrderPayment.objects.select_for_update().get(order=order)
        payment.authority = result['authority']
        payment.amount = order.total_amount
        payment.status = OrderPayment.Status.PENDING
        payment.raw_response = result
        payment.save(update_fields=['authority', 'amount', 'status', 'raw_response'])
    return client.start_url(result['authority'])


@transaction.atomic
def verify_online_payment(order, authority: str) -> bool:
    """Idempotent server-side verification; only code 100/101 means paid."""
    payment = OrderPayment.objects.select_for_update().get(order=order)
    if payment.status == OrderPayment.Status.VERIFIED:
        return True
    if not authority or (payment.authority and payment.authority != authority):
        return False
    if payment.status == OrderPayment.Status.FAILED and payment.authority == authority:
        return False

    fresh = Order.objects.select_for_update().get(pk=order.pk)
    client = StoreZarinPalClient(fresh.store)
    try:
        result = client.verify(amount=int(fresh.total_amount), authority=authority)
    except Exception as exc:
        # A temporary network failure is NOT proof of non-payment. Keep the
        # authority so a later recheck can still recover a successful payment.
        logger.warning('ZarinPal verify unreachable for order %s: %s', fresh.pk, exc)
        payment.status = OrderPayment.Status.UNKNOWN
        payment.raw_response = {**payment.raw_response, 'verify_error': str(exc)}
        payment.save(update_fields=['status', 'raw_response'])
        return False

    if not result.get('ok'):
        payment.status = OrderPayment.Status.FAILED
        payment.raw_response = result.get('raw') or result
        payment.save(update_fields=['status', 'raw_response'])
        return False

    payment.status = OrderPayment.Status.VERIFIED
    payment.ref_id = str(result.get('ref_id') or '')
    payment.raw_response = result.get('raw') or result
    payment.verified_at = timezone.now()
    payment.save(update_fields=['status', 'ref_id', 'raw_response', 'verified_at'])

    previous_status = fresh.status
    if fresh.payment_status != Order.PaymentStatus.PAID:
        fresh.payment_status = Order.PaymentStatus.PAID
        if fresh.status == Order.Status.PENDING_PAYMENT:
            # A verified online payment is an implicit store acceptance: the
            # kitchen and courier can start as soon as the gateway confirms.
            fresh.status = Order.Status.ACCEPTED
            fresh.accepted_at = timezone.now()
            fresh.append_history(fresh.status, 'پرداخت آنلاین تأیید شد — پذیرش خودکار')
            # PRD 15.3 — the coupon is consumed only now that the payment (and
            # with it the acceptance) actually went through.
            _commit_order_coupon(fresh)
        fresh.save(update_fields=[
            'payment_status', 'status', 'accepted_at', 'status_history',
            'updated_at', 'discount_amount', 'total_amount',
        ])
        log_action(
            action='order.paid', store=fresh.store, object_type='Order', object_id=fresh.pk,
            data={'ref_id': payment.ref_id, 'total': str(fresh.total_amount)},
        )
    publish_order_event(fresh.store, 'payment.confirmed', fresh)
    if fresh.status != previous_status:
        publish_order_event(
            fresh.store, 'order.status_changed', fresh,
            from_status=previous_status, to_status=fresh.status,
        )
    queue_order_status_notifications(fresh, 'payment.confirmed')
    return True


def set_order_status(order, new_status: str, *, note=''):
    if new_status not in Order.Status.values:
        raise OrderError('وضعیت نامعتبر است.')
    if new_status == order.status:
        return order
    with transaction.atomic():
        fresh = Order.objects.select_for_update().get(pk=order.pk)
        old = fresh.status
        if new_status == old:
            return fresh
        if new_status not in ALLOWED_TRANSITIONS.get(old, set()):
            raise OrderError(
                f'انتقال از «{Order.Status(old).label}» به «{Order.Status(new_status).label}» مجاز نیست.'
            )
        fresh.status = new_status
        fresh.append_history(new_status, note)
        if new_status in (Order.Status.CANCELLED, Order.Status.REFUNDED):
            restore_order_stock(fresh)
            fresh.refresh_from_db(fields=['stock_restored'])
        now = timezone.now()
        if new_status == Order.Status.ACCEPTED:
            fresh.accepted_at = now
            # PRD 15.3 — a staff-accepted order now reserves its coupon slot.
            _commit_order_coupon(fresh)
        elif new_status == Order.Status.PREPARING:
            fresh.prepared_at = now
        elif new_status == Order.Status.COMPLETED:
            fresh.delivered_at = now
        fresh.save()

        # PRD 19 — loyalty points are earned once, when the order is delivered.
        if new_status == Order.Status.COMPLETED:
            try:
                from apps.loyalty.services import earn_for_order

                earn_for_order(fresh)
            except Exception:
                logger.exception('Loyalty earn failed for order %s', fresh.pk)

        # PRD 19 — a rejected/cancelled/refunded order gives its points back.
        if new_status in (
            Order.Status.REJECTED, Order.Status.CANCELLED, Order.Status.REFUNDED,
        ):
            try:
                from apps.loyalty.services import revoke_order_points

                revoke_order_points(fresh)
            except Exception:
                logger.exception('Loyalty revoke failed for order %s', fresh.pk)

        # PRD 13 — keep the courier lifecycle in sync with cancellations.
        if new_status in (Order.Status.CANCELLED, Order.Status.REFUNDED):
            try:
                from apps.delivery.services import DeliveryError, set_delivery_status

                set_delivery_status(fresh, 'cancelled')
            except DeliveryError:
                pass  # Already cancelled, or no delivery row for this order.
            except Exception:
                logger.exception('Delivery cancellation failed for order %s', fresh.pk)

        log_action(
            action='order.status_changed', store=fresh.store,
            object_type='Order', object_id=fresh.pk,
            data={'from': old, 'to': new_status, 'note': note},
        )
    publish_order_event(fresh.store, 'order.status_changed', fresh, from_status=old, to_status=new_status)
    queue_order_status_notifications(fresh, new_status)
    return fresh


def set_order_payment_status(order, new_status: str, *, note=''):
    """Change an order's payment status from the store panel.

    Online payments are never trusted blindly: marking one as paid re-verifies
    the saved authority with the gateway, so staff cannot create a free order
    by hand. Cash/counter orders can be corrected directly.
    """
    if new_status not in Order.PaymentStatus.values:
        raise OrderError('وضعیت پرداخت نامعتبر است.')
    with transaction.atomic():
        fresh = Order.objects.select_for_update().get(pk=order.pk)
        old = fresh.payment_status
        if new_status == old:
            return fresh
        if new_status not in PAYMENT_STATUS_TRANSITIONS.get(old, set()):
            raise OrderError(
                f'انتقال از «{Order.PaymentStatus(old).label}» به '
                f'«{Order.PaymentStatus(new_status).label}» مجاز نیست.'
            )

        if new_status == Order.PaymentStatus.PAID and fresh.payment_method == Order.PaymentMethod.ONLINE:
            payment = OrderPayment.objects.filter(order=fresh).first()
            if not payment or not payment.authority:
                raise OrderError('برای این سفارش کد پرداخت آنلاینی ثبت نشده است.')
            try:
                confirmed = verify_online_payment(fresh, payment.authority)
            except Exception:
                logger.exception('Manual payment recheck failed for order %s', fresh.pk)
                confirmed = False
            if not confirmed:
                raise OrderError(
                    'پرداخت آنلاین تنها پس از تأیید درگاه ثبت میشود؛ '
                    'از لینک پرداخت یا بازبررسی خودکار استفاده کنید.'
                )
            fresh.refresh_from_db()
            if fresh.payment_status != Order.PaymentStatus.PAID:
                fresh.payment_status = Order.PaymentStatus.PAID
                if fresh.status == Order.Status.PENDING_PAYMENT:
                    fresh.status = Order.Status.ACCEPTED
                    fresh.accepted_at = timezone.now()
                    fresh.append_history(fresh.status, 'تأیید دستی پرداخت آنلاین — پذیرش خودکار')
                    # PRD 15.3 — staff-confirmed online payment implies acceptance.
                    _commit_order_coupon(fresh)
                fresh.save(update_fields=[
                    'payment_status', 'status', 'accepted_at', 'status_history', 'updated_at',
                ])
            result_status = fresh.payment_status
            source = 'gateway_recheck'
        else:
            fresh.payment_status = new_status
            fresh.save(update_fields=['payment_status', 'updated_at'])
            result_status = new_status
            source = 'manual'

        log_action(
            action='order.payment_status_changed', store=fresh.store,
            object_type='Order', object_id=fresh.pk,
            data={'from': old, 'to': result_status, 'note': note, 'source': source},
        )

        # PRD 19 — a refunded payment gives the order's points back too.
        if result_status == Order.PaymentStatus.REFUNDED:
            try:
                from apps.loyalty.services import revoke_order_points

                revoke_order_points(fresh)
            except Exception:
                logger.exception('Loyalty revoke failed for order %s', fresh.pk)
    publish_order_event(
        fresh.store, 'payment.status_changed', fresh,
        from_status=old, to_status=result_status,
    )
    return fresh


@transaction.atomic
def create_reservation(store, *, customer_name, phone, reserve_date, reserve_time,
                       party_size=2, table=None, note=''):
    if store.status != Store.Status.ACTIVE:
        raise OrderError('این فروشگاه در حال حاضر رزرو نمیپذیرد.')
    cfg = get_settings(store)
    if not cfg.reservation_enabled:
        raise OrderError('رزرو میز توسط این فروشگاه فعال نیست.')
    customer_name = (customer_name or '').strip()
    phone = (phone or '').strip()
    if not customer_name or len(phone) < 8:
        raise OrderError('نام و شماره موبایل الزامی است.')
    if table is not None and table.store_id != store.pk:
        raise OrderError('میز انتخابشده به این فروشگاه تعلق ندارد.')
    if reserve_date < timezone.localdate():
        raise OrderError('تاریخ رزرو نمی‌تواند در گذشته باشد.')
    try:
        size = int(party_size)
    except (TypeError, ValueError):
        raise OrderError('تعداد نفرات نامعتبر است.')
    if size < 1 or size > 50:
        raise OrderError('تعداد نفرات باید بین ۱ و ۵۰ باشد.')

    reservation = Reservation.objects.create(
        store=store, table=table, customer_name=customer_name, phone=phone,
        reserve_date=reserve_date, reserve_time=reserve_time, party_size=size,
        note=(note or '').strip()[:500],
    )
    log_action(
        action='reservation.created', store=store, object_type='Reservation',
        object_id=reservation.pk,
        data={'date': str(reserve_date), 'time': str(reserve_time), 'party': size},
    )
    publish_reservation_event(store, 'reservation.created', reservation)
    return reservation


def set_reservation_status(store, reservation, new_status, *, request=None):
    """Move a reservation along its allowed lifecycle and broadcast the change."""
    if new_status not in Reservation.Status.values:
        raise OrderError('وضعیت نامعتبر است.')
    with transaction.atomic():
        fresh = Reservation.objects.select_for_update().get(
            pk=reservation.pk, store=store,
        )
        old = fresh.status
        if new_status == old:
            return fresh
        if new_status not in RESERVATION_STATUS_TRANSITIONS.get(old, set()):
            raise OrderError(
                f'انتقال از «{Reservation.Status(old).label}» به '
                f'«{Reservation.Status(new_status).label}» مجاز نیست.'
            )
        fresh.status = new_status
        fresh.save(update_fields=['status', 'updated_at'])
        log_action(
            action='reservation.status_changed', request=request, store=store,
            object_type='Reservation', object_id=fresh.pk,
            data={'from': old, 'to': new_status},
        )
    publish_reservation_event(
        store, 'reservation.status_changed', fresh,
        from_status=old, to_status=new_status,
    )
    return fresh
