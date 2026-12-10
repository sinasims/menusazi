"""Sales report view for the store panel (PRD sections 20–21)."""
from django.shortcuts import render

from apps.core.jalali import format_jalali, jalali_day
from apps.dashboard.decorators import role_required, store_panel_required

from . import services

ALLOWED_RANGES = (7, 30, 90)


@store_panel_required
@role_required('owner', 'manager', 'staff')
def analytics_report(request):
    """Tenant-scoped report with a CSS-only daily bar chart."""
    try:
        days = int(request.GET.get('days', 30))
    except (TypeError, ValueError):
        days = 30
    if days not in ALLOWED_RANGES:
        days = 30

    store = request.panel_store
    daily = services.daily_sales(store, days)
    peak = max((entry['total'] for entry in daily), default=0)

    label_step = 1 if days == 7 else (3 if days == 30 else 10)
    for index, entry in enumerate(daily):
        # Minimum height keeps zero-sale days visible without inventing data.
        entry['bar_height'] = 3 if not entry['total'] else max(
            6, round(entry['total'] * 100 / peak),
        )
        entry['jalali_date'] = format_jalali(entry['date'])
        entry['label'] = str(jalali_day(entry['date']))
        entry['show_label'] = index % label_step == 0 or index == len(daily) - 1

    context = {
        'panel_section': 'analytics',
        'days': days,
        'ranges': ALLOWED_RANGES,
        'daily': daily,
        'peak': peak,
        'total_sales': sum(entry['total'] for entry in daily),
        'total_orders': sum(entry['orders'] for entry in daily),
        'paid_orders': sum(entry['paid'] for entry in daily),
        'average_order': services.avg_order_value(store),
        'top_products': services.top_products(store, 10),
        'slow_products': services.slow_products(store, 10, days=days),
        'status_breakdown': services.status_breakdown(store),
        'payment_breakdown': services.payment_breakdown(store),
        'repeat_customers': services.repeat_customers(store),
    }
    return render(request, 'dashboard/analytics_report.html', context)
