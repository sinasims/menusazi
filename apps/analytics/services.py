"""Read-only analytics helpers for the store panel (PRD sections 20–21).

Every query starts from the tenant object (``store.orders`` / ``store.products``)
so data can never leak between stores. All days are resolved with
``django.utils.timezone`` (project TIME_ZONE = Asia/Tehran), never with the
server's local clock.

Money values are Toman integers; Decimal totals from the ORM are truncated via
``_as_int`` so the dashboard receives simple JSON-friendly values.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Avg, Count, Sum
from django.utils import timezone

from apps.orders.models import Order, OrderItem

# Refunds and cancellations are not part of sales performance.
_INACTIVE_STATUSES = (
    Order.Status.CANCELLED,
    Order.Status.REJECTED,
    Order.Status.REFUNDED,
)
_ACTIVE_STATUSES = tuple(
    value for value, _label in Order.Status.choices if value not in _INACTIVE_STATUSES
)
MAX_DAYS = 365


def _as_int(value):
    """Decimal / None / str -> plain int (never raises on empty aggregates)."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _window(days):
    """Return ``(days, start_date, aware_start, aware_end)`` for a trailing window."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(days, MAX_DAYS))

    today = timezone.localdate()
    start_date = today - timedelta(days=days - 1)
    tz = timezone.get_current_timezone()
    aware_start = datetime.combine(start_date, time.min, tzinfo=tz)
    aware_end = datetime.combine(today + timedelta(days=1), time.min, tzinfo=tz)
    return days, start_date, aware_start, aware_end


def daily_sales(store, days=30):
    """Trailing ``days`` sales series, oldest day first, one row per calendar day.

    Each row is ``{'date': 'YYYY-MM-DD', 'total': int, 'orders': int, 'paid': int}``.
    ``total`` sums final order amounts (Toman), ``orders`` counts active orders and
    ``paid`` counts orders whose payment status is ``paid``.
    """
    days, start_date, aware_start, aware_end = _window(days)
    buckets = defaultdict(lambda: {'total': 0, 'orders': 0, 'paid': 0})

    rows = store.orders.filter(
        created_at__gte=aware_start,
        created_at__lt=aware_end,
        status__in=_ACTIVE_STATUSES,
    ).values_list('created_at', 'total_amount', 'payment_status')
    for created_at, total_amount, payment_status in rows:
        day = timezone.localdate(created_at).isoformat()
        bucket = buckets[day]
        bucket['total'] += _as_int(total_amount)
        bucket['orders'] += 1
        if payment_status == Order.PaymentStatus.PAID:
            bucket['paid'] += 1

    result = []
    for offset in range(days):
        date = (start_date + timedelta(days=offset)).isoformat()
        bucket = buckets.get(date, {'total': 0, 'orders': 0, 'paid': 0})
        result.append({
            'date': date,
            'total': _as_int(bucket['total']),
            'orders': _as_int(bucket['orders']),
            'paid': _as_int(bucket['paid']),
        })
    return result


def top_products(store, limit=10):
    """Best-selling order lines: ``[{'name', 'qty', 'revenue'}, ...]``.

    Uses the immutable ``OrderItem.product_name`` snapshot so later menu edits
    never rewrite historical reports.
    """
    try:
        limit = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        limit = 10

    rows = (
        OrderItem.objects.filter(
            order__store=store,
            order__status__in=_ACTIVE_STATUSES,
        )
        .values('product_name')
        .annotate(qty=Sum('quantity'), revenue=Sum('line_total'))
        .order_by('-qty', '-revenue', 'product_name')[:limit]
    )
    return [
        {
            'name': row['product_name'],
            'qty': _as_int(row['qty']),
            'revenue': _as_int(row['revenue']),
        }
        for row in rows
    ]


def slow_products(store, limit=10, days=30):
    """Published products with the fewest sales in the trailing window.

    Unsold products are included with zero values, so they surface in the
    report instead of being hidden by an inner join.
    """
    try:
        limit = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        limit = 10
    _days, _start_date, aware_start, aware_end = _window(days)

    sales = defaultdict(lambda: {'qty': 0, 'revenue': 0})
    rows = (
        OrderItem.objects.filter(
            order__store=store,
            order__created_at__gte=aware_start,
            order__created_at__lt=aware_end,
            order__status__in=_ACTIVE_STATUSES,
            product_id__isnull=False,
        )
        .values('product_id')
        .annotate(qty=Sum('quantity'), revenue=Sum('line_total'))
    )
    for row in rows:
        sales[row['product_id']] = {
            'qty': _as_int(row['qty']),
            'revenue': _as_int(row['revenue']),
        }

    products = []
    for product in store.products.filter(is_published=True).only('pk', 'name'):
        values = sales.get(product.pk, {'qty': 0, 'revenue': 0})
        products.append({
            'name': product.name,
            'qty': values['qty'],
            'revenue': values['revenue'],
        })
    products.sort(key=lambda item: (item['qty'], item['name']))
    return products[:limit]


def product_sales(store):
    """Sold quantity per published product, keyed by product id.

    Shared by the public menu (ranking + the «پرفروش‌ترین‌ها» section) and
    anything else that needs popularity without going through the analytics
    report. Cancelled / rejected / refunded orders never count — the same
    ``_ACTIVE_STATUSES`` rule the analytics module uses.
    """
    rows = (
        OrderItem.objects.filter(
            order__store=store,
            order__status__in=_ACTIVE_STATUSES,
            product_id__isnull=False,
        )
        .values('product_id')
        .annotate(qty=Sum('quantity'))
    )
    return {row['product_id']: _as_int(row['qty']) for row in rows}


def status_breakdown(store):
    """Count every order status (including zero-count ones), in PRD order."""
    counts = dict(
        store.orders.values('status')
        .annotate(count=Count('pk'))
        .values_list('status', 'count')
    )
    return [
        {
            'status': value,
            'label': label,
            'count': _as_int(counts.get(value, 0)),
        }
        for value, label in Order.Status.choices
    ]


def payment_breakdown(store):
    """Count and sum each payment method (including zero-count ones)."""
    rows = {
        method: (count, total)
        for method, count, total in (
            store.orders.values('payment_method')
            .annotate(count=Count('pk'), total=Sum('total_amount'))
            .values_list('payment_method', 'count', 'total')
        )
    }
    result = []
    for value, label in Order.PaymentMethod.choices:
        count, total = rows.get(value, (0, 0))
        result.append({
            'method': value,
            'label': label,
            'count': _as_int(count),
            'total': _as_int(total),
        })
    return result


def avg_order_value(store):
    """Mean final amount of active orders, as an integer number of Toman."""
    average = store.orders.exclude(
        status__in=_INACTIVE_STATUSES,
    ).aggregate(average=Avg('total_amount'))['average']
    return _as_int(average)


def repeat_customers(store):
    """Phones with more than one non-cancelled / non-refunded order."""
    rows = (
        store.orders.exclude(status__in=_INACTIVE_STATUSES)
        .exclude(phone='')
        .values('phone')
        .annotate(orders=Count('pk'), total=Sum('total_amount'))
        .filter(orders__gt=1)
        .order_by('-orders', 'phone')
    )
    return [
        {
            'phone': row['phone'],
            'orders': _as_int(row['orders']),
            'total': _as_int(row['total']),
        }
        for row in rows
    ]


def unpaid_order_count(store):
    """Active orders still awaiting payment (used by manager insights)."""
    return store.orders.filter(
        payment_status=Order.PaymentStatus.UNPAID,
        status__in=_ACTIVE_STATUSES,
    ).count()
