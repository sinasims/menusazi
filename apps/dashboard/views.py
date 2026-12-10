from django.shortcuts import render

from apps.subscriptions.services import get_current_subscription
from apps.tables.models import Table
from apps.tenants.services import store_menu_url

from .decorators import store_panel_required


@store_panel_required
def overview(request):
    store = request.panel_store
    subscription = get_current_subscription(store)

    products = store.products.all()
    context = {
        'panel_section': 'overview',
        'subscription': subscription,
        'menu_url': store_menu_url(store),
        'stats': {
            'products': products.count(),
            'published': products.filter(is_published=True).count(),
            'categories': store.categories.count(),
            'tables': Table.objects.filter(store=store).count(),
            'staff': store.memberships.count(),
        },
        'welcome': request.GET.get('welcome') == '1',
    }
    return render(request, 'dashboard/overview.html', context)
