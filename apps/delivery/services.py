"""Delivery pricing, assignment and lifecycle helpers (PRD section 13).

All functions raise :class:`DeliveryError` with a user-facing Persian message;
callers (panel views, APIs) do not need to know about Django exceptions.
"""
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_action
from apps.orders.models import Order, StoreOrderSettings
from apps.orders.notifications import publish_order_event

from .models import Courier, Delivery, DeliveryZone
from .notifications import publish_courier_event


class DeliveryError(Exception):
    """User-facing delivery error with a safe Persian message."""


# The only status changes the panel / courier may perform.
ALLOWED_TRANSITIONS = {
    Delivery.Status.PENDING_ASSIGNMENT: {Delivery.Status.ASSIGNED, Delivery.Status.CANCELLED},
    Delivery.Status.ASSIGNED: {Delivery.Status.PICKED_UP, Delivery.Status.CANCELLED},
    Delivery.Status.PICKED_UP: {Delivery.Status.IN_TRANSIT, Delivery.Status.CANCELLED},
    Delivery.Status.IN_TRANSIT: {
        Delivery.Status.DELIVERED, Delivery.Status.FAILED, Delivery.Status.CANCELLED,
    },
    Delivery.Status.FAILED: {Delivery.Status.ASSIGNED},
    Delivery.Status.DELIVERED: set(),
    Delivery.Status.CANCELLED: set(),
}

# A courier only sees orders currently entrusted to them.
COURIER_VISIBLE_STATUSES = {
    Delivery.Status.ASSIGNED, Delivery.Status.PICKED_UP,
    Delivery.Status.IN_TRANSIT, Delivery.Status.DELIVERED,
}

# Courier actions only make sense after the store confirmed the order.
# Cancellation / failure stay allowed at any point so cleanup never deadlocks.
FULFILLMENT_ORDER_STATUSES = {
    Order.Status.ACCEPTED, Order.Status.PREPARING, Order.Status.READY,
}
SAFE_DELIVERY_STATUSES = {Delivery.Status.CANCELLED, Delivery.Status.FAILED}


def _require_accepted_order(order, new_status=None):
    """Reject courier progress until the store has accepted the order."""
    if new_status in SAFE_DELIVERY_STATUSES:
        return
    # Re-read: callers may hold a row loaded before the store accepted it.
    status = Order.objects.filter(pk=order.pk).values_list('status', flat=True).first()
    status = status or order.status
    if status in (Order.Status.PENDING_PAYMENT, Order.Status.AWAITING_ACCEPTANCE):
        raise DeliveryError('سفارش هنوز تایید نشده است؛ ابتدا آن را بپذیرید.')
    if status not in FULFILLMENT_ORDER_STATUSES:
        raise DeliveryError('وضعیت فعلی سفارش اجازه تغییر ارسال را نمیدهد.')


def _amount(value) -> Decimal:
    try:
        return Decimal(str(value if value is not None else 0))
    except (InvalidOperation, TypeError, ValueError):
        raise DeliveryError('مبلغ سفارش نامعتبر است.')


def zone_fee_for(store, items_amount, zone=None) -> Decimal:
    """Return the delivery fee (Toman) for ``items_amount``.

    A zone enforces its own ``min_order`` / ``free_over`` / ``fee``. When no
    zone is supplied the store's general ordering settings are used, so older
    checkout flows keep their previous behaviour.
    """
    amount = _amount(items_amount)

    if zone is not None:
        if isinstance(zone, (int, str)) and str(zone).isdigit():
            zone = DeliveryZone.objects.filter(pk=zone, store=store).first()
            if zone is None:
                raise DeliveryError('منطقه ارسال انتخابشده معتبر نیست.')
        if not isinstance(zone, DeliveryZone):
            raise DeliveryError('منطقه ارسال انتخابشده معتبر نیست.')
        if zone.store_id and store.pk and zone.store_id != store.pk:
            raise DeliveryError('منطقه ارسال انتخابشده به این فروشگاه تعلق ندارد.')
        if not zone.is_active:
            raise DeliveryError('این منطقه ارسال غیرفعال است.')
        minimum = _amount(zone.min_order)
        if minimum and amount < minimum:
            raise DeliveryError(f'حداقل مبلغ سفارش در این منطقه {int(minimum):,} تومان است.')
        free_over = zone.free_over
        if free_over is not None and amount >= _amount(free_over):
            return Decimal('0')
        return _amount(zone.fee)

    cfg, _ = StoreOrderSettings.objects.get_or_create(store=store)
    minimum = _amount(cfg.min_order_amount)
    if minimum and amount < minimum:
        raise DeliveryError(f'حداقل مبلغ سفارش {int(minimum):,} تومان است.')
    return _amount(cfg.delivery_fee)


def ensure_delivery(order) -> Delivery:
    """Get (or create) the Delivery row for a delivery order."""
    if order.order_type != Order.OrderType.DELIVERY:
        raise DeliveryError('ارسال فقط برای سفارشهای تحویل به آدرس امکانپذیر است.')
    delivery, _ = Delivery.objects.get_or_create(
        order=order, defaults={'store': order.store},
    )
    return delivery


def assign_courier(order, courier, *, request=None) -> Delivery:
    """Assign an active, tenant-owned courier to a pending/failed delivery."""
    _require_accepted_order(order)

    # Re-read the courier: a caller may hold a stale object whose is_active
    # flag was changed after it was loaded. Lock the delivery row so two
    # parallel requests cannot both pass the status check.
    courier_id = courier.pk if isinstance(courier, Courier) else courier
    with transaction.atomic():
        delivery = ensure_delivery(order)
        delivery = Delivery.objects.select_for_update().get(pk=delivery.pk)
        courier = Courier.objects.filter(pk=courier_id, store=order.store).first()
        if courier is None:
            raise DeliveryError('پیک انتخابشده معتبر نیست.')
        if courier.store_id != order.store_id:
            raise DeliveryError('پیک انتخابشده به این فروشگاه تعلق ندارد.')
        if not courier.is_active:
            raise DeliveryError('این پیک غیرفعال است.')
        if delivery.status not in {
            Delivery.Status.PENDING_ASSIGNMENT, Delivery.Status.FAILED,
        }:
            raise DeliveryError('وضعیت فعلی ارسال اجازه تعیین پیک را نمیدهد.')

        delivery.courier = courier
        delivery.status = Delivery.Status.ASSIGNED
        delivery.assigned_at = timezone.now()
        delivery.picked_up_at = None
        delivery.delivered_at = None
        delivery.save(update_fields=[
            'courier', 'status', 'assigned_at', 'picked_up_at',
            'delivered_at', 'updated_at',
        ])
    log_action(
        action='delivery.courier_assigned', request=request, store=order.store,
        object_type='Delivery', object_id=delivery.pk,
        data={'order': order.order_no, 'courier': courier.name},
    )
    publish_courier_event(courier, 'delivery.assigned', delivery)
    publish_order_event(
        order.store, 'order.delivery_assigned', order, courier=courier.name,
    )
    return delivery


def set_delivery_status(order, new_status, *, request=None) -> Delivery:
    """Move a delivery along the allowed lifecycle; never skip a step."""
    if new_status not in Delivery.Status.values:
        raise DeliveryError('وضعیت ارسال نامعتبر است.')

    with transaction.atomic():
        delivery = ensure_delivery(order)
        delivery = Delivery.objects.select_for_update().get(pk=delivery.pk)
        _require_accepted_order(order, new_status)
        old_status = delivery.status
        if new_status not in ALLOWED_TRANSITIONS.get(old_status, set()):
            raise DeliveryError(
                f'تغییر وضعیت از «{delivery.get_status_display()}» به '
                f'«{Delivery.Status(new_status).label}» مجاز نیست.'
            )

        now = timezone.now()
        delivery.status = new_status
        update_fields = ['status', 'updated_at']
        if new_status == Delivery.Status.ASSIGNED and not delivery.assigned_at:
            delivery.assigned_at = now
            update_fields.append('assigned_at')
        elif new_status == Delivery.Status.PICKED_UP:
            delivery.picked_up_at = now
            update_fields.append('picked_up_at')
        elif new_status == Delivery.Status.DELIVERED:
            delivery.delivered_at = now
            update_fields.append('delivered_at')
        delivery.save(update_fields=update_fields)

    log_action(
        action='delivery.status_changed', request=request, store=order.store,
        object_type='Delivery', object_id=delivery.pk,
        data={'order': order.order_no, 'from': old_status, 'to': new_status},
    )
    if delivery.courier_id and delivery.courier.is_active:
        publish_courier_event(
            delivery.courier, 'delivery.status_changed', delivery,
        )
    # The store panel follows every courier action in place (no reload).
    publish_order_event(
        order.store, 'order.delivery_status_changed', order,
        delivery_status=delivery.status,
        delivery_status_label=delivery.get_status_display(),
        courier=delivery.courier.name if delivery.courier_id else '',
    )
    return delivery


def courier_can_see(courier_user, order) -> bool:
    """True only when the given user owns the courier assigned to ``order``.

    Accepts a User, a user id, or a Courier instance. Unassigned, failed and
    cancelled deliveries are not visible to couriers.
    """
    if courier_user is None:
        return False
    if isinstance(courier_user, Courier):
        courier_user = courier_user.user
    elif isinstance(courier_user, (int, str)) and str(courier_user).isdigit():
        courier_user = get_user_model().objects.filter(pk=courier_user).first()
    if courier_user is None or not getattr(courier_user, 'is_authenticated', False):
        return False
    if getattr(order, 'store_id', None) is None:
        return False
    return Delivery.objects.filter(
        order=order, store_id=order.store_id, courier__user=courier_user,
        status__in=COURIER_VISIBLE_STATUSES,
    ).exists()
