"""Live payload fragments pushed over WebSocket.

Every live client applies these patches directly to the DOM, so no HTTP
``fetch``/refresh is needed after the initial page load. The payload is sent
only to authenticated dashboard users on that store channel. Option lists travel
too, tagged with the capability required to use them; each browser filters
them with its own role before rebuilding a select or a set of buttons.
"""
from apps.dashboard.permissions import KITCHEN_STATUS_TARGETS
from apps.delivery.models import Delivery
from apps.orders.models import Order, Reservation


def _model_choices(choices, value):
    """Return the Persian label for a TextChoices value (safe for bad data)."""
    if not value:
        return ''
    try:
        return choices(value).label
    except (ValueError, TypeError):
        return ''


def _ordered(values, choices):
    """TextChoices order, with unknown values appended safely."""
    order = list(choices.values)
    unique = []
    for value in values:
        if value not in unique:
            unique.append(value)
    return sorted(unique, key=lambda value: order.index(value) if value in order else len(order))


def _status_options(current):
    """Current order status plus server-approved next states, with capabilities."""
    # Imported lazily: orders.services imports orders.notifications, which
    # imports this module.
    from apps.orders.services import ALLOWED_TRANSITIONS

    values = [current] + [
        value for value in ALLOWED_TRANSITIONS.get(current, set()) if value != current
    ]
    return [
        {
            'value': value,
            'label': _model_choices(Order.Status, value),
            'capability': (
                'orders.kitchen_status' if value in KITCHEN_STATUS_TARGETS
                else 'orders.status'
            ),
        }
        for value in _ordered(values, Order.Status)
        if value
    ]


def _reservation_status_options(current):
    """Current reservation state plus only its server-approved next states."""
    from apps.orders.services import RESERVATION_STATUS_TRANSITIONS

    values = [current] + [
        value for value in RESERVATION_STATUS_TRANSITIONS.get(current, set())
        if value != current
    ]
    return [
        {
            'value': value,
            'label': _model_choices(Reservation.Status, value),
            'capability': 'reservations.manage',
        }
        for value in _ordered(values, Reservation.Status)
        if value
    ]


def _payment_options(current):
    from apps.orders.services import PAYMENT_STATUS_TRANSITIONS

    values = [current] + [
        value for value in PAYMENT_STATUS_TRANSITIONS.get(current, set()) if value != current
    ]
    return [
        {
            'value': value,
            'label': _model_choices(Order.PaymentStatus, value),
            'capability': 'payments.manage',
        }
        for value in _ordered(values, Order.PaymentStatus)
        if value
    ]


def _delivery_options(current):
    """Next delivery states a store dispatcher may choose (never the current one)."""
    from apps.delivery.services import ALLOWED_TRANSITIONS

    return [
        {
            'value': value,
            'label': _model_choices(Delivery.Status, value),
            'capability': 'delivery.manage',
        }
        for value in _ordered(ALLOWED_TRANSITIONS.get(current, set()), Delivery.Status)
        if value
    ]


def _couriers(store):
    """Active courier names/ids only — no phone numbers cross the socket."""
    if store is None:
        return []
    return [
        {'id': courier.pk, 'name': courier.name}
        for courier in store.couriers.filter(is_active=True).order_by('name')
    ]


def order_patch(order):
    """Return the live fields of one order, without customer PII.

    Callers often pass an instance captured before the change being broadcast
    (e.g. ``assign_courier(order, ...)`` right after acceptance). Re-reading
    the committed row keeps status, payment and control options in sync with
    what is really in the database.
    """
    if order is None:
        return {}
    row = (
        Order.objects.filter(pk=order.pk)
        .select_related('table')
        .prefetch_related('items')
        .first()
    )
    if row is None:
        return {}
    delivery = (
        Delivery.objects.filter(order_id=row.pk)
        .select_related('courier').first()
    )

    from apps.delivery.services import FULFILLMENT_ORDER_STATUSES

    dispatch_ready = (
        row.order_type == Order.OrderType.DELIVERY
        and row.status in FULFILLMENT_ORDER_STATUSES
    )
    # Assignment is only valid before a courier is entrusted (or after a
    # failure); the board hides the form for already-assigned deliveries.
    assignable = (
        dispatch_ready
        and delivery is not None
        and delivery.status in {
            Delivery.Status.PENDING_ASSIGNMENT, Delivery.Status.FAILED,
        }
    )
    delivery_status = getattr(delivery, 'status', '') or ''
    from django.utils import timezone
    from apps.core.jalali import format_jalali
    from apps.core.utils import fa_digits

    created = timezone.localtime(row.created_at) if row.created_at else None
    items = []
    for item in row.items.all():
        items.append({
            'name': item.product_name,
            'quantity': int(item.quantity or 0),
            'options': item.options or '',
            'line_total': int(item.line_total or 0),
        })
    return {
        'order_id': row.pk,
        'order_no': row.display_number,
        'status': row.status,
        'status_label': _model_choices(Order.Status, row.status),
        'status_options': _status_options(row.status),
        'payment_status': row.payment_status,
        'payment_status_label': _model_choices(Order.PaymentStatus, row.payment_status),
        'payment_method_label': _model_choices(Order.PaymentMethod, row.payment_method),
        'payment_options': _payment_options(row.payment_status),
        'delivery_status': delivery_status,
        'delivery_status_label': _model_choices(Delivery.Status, delivery_status),
        'delivery_options': _delivery_options(delivery_status),
        'courier_name': (
            delivery.courier.name if delivery is not None and delivery.courier_id else ''
        ),
        'assignable': assignable,
        'dispatch_ready': dispatch_ready,
        'couriers': _couriers(row.store) if (assignable or dispatch_ready) else [],
        'total': int(row.total_amount or 0),
        'order_type_label': _model_choices(Order.OrderType, row.order_type),
        'table_name': row.table.name if row.table_id else '',
        'customer_name': row.customer_name or '',
        'phone': row.phone or '',
        'created_at_jalali': format_jalali(created) if created else '',
        'created_at_time': fa_digits(created.strftime('%H:%M')) if created else '',
        'items': items,
    }


def reservation_patch(reservation):
    """Return the live fields of one reservation (no phone or note)."""
    if reservation is None:
        return {}
    return {
        'reservation_id': reservation.pk,
        'status': reservation.status,
        'status_label': _model_choices(Reservation.Status, reservation.status),
        'status_options': _reservation_status_options(reservation.status),
    }


def delivery_patch(delivery):
    """Return the courier's live delivery state and the next allowed actions."""
    if delivery is None:
        return {}
    # Imported lazily to avoid an import cycle: delivery.services imports
    # orders.notifications, which imports this module.
    from apps.delivery.services import ALLOWED_TRANSITIONS, courier_can_see

    courier_statuses = {
        Delivery.Status.PICKED_UP,
        Delivery.Status.IN_TRANSIT,
        Delivery.Status.DELIVERED,
        Delivery.Status.FAILED,
    }
    values = sorted(
        ALLOWED_TRANSITIONS.get(delivery.status, set()) & courier_statuses,
        key=lambda item: list(Delivery.Status.values).index(item),
    )
    return {
        'delivery_id': delivery.pk,
        'order_id': delivery.order_id,
        'order_no': delivery.order.display_number,
        'status': delivery.status,
        'status_label': _model_choices(Delivery.Status, delivery.status),
        'courier_visible': (
            courier_can_see(delivery.courier, delivery.order)
            if delivery.courier_id else False
        ),
        'options': [
            {'value': value, 'label': _model_choices(Delivery.Status, value)}
            for value in values
        ],
    }
