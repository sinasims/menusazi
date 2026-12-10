"""Assistant page for the store panel (PRD 20–21)."""
from django.shortcuts import render

from apps.catalog.utils import normalize_terms
from apps.dashboard.decorators import role_required, store_panel_required

from . import services
from .models import AssistantUsage


@store_panel_required
@role_required('owner', 'manager', 'staff')
def assistant_page(request):
    """Offline customer Q&A plus rule-based manager insights (read-only)."""
    store = request.panel_store
    answer = None
    product_cards = []
    insights = []
    error = None
    query = (request.POST.get('query') or '').strip()
    budget = (request.POST.get('budget') or '').strip()

    if request.method == 'POST':
        if not query:
            error = 'لطفاً سوال خود را وارد کنید.'
        else:
            try:
                services.record_usage(
                    store, request.user, AssistantUsage.Scope.CUSTOMER, query,
                )
            except services.AssistantLimitExceeded as exc:
                error = str(exc)
            else:
                result = services.suggest_for_customer(store, query, budget or None)
                answer = result['answer']
                for product in result['products']:
                    product_cards.append({
                        'name': product.name,
                        'price': services._money(services._price(product)),
                        'tags': normalize_terms(getattr(product, 'tags', None)),
                        'allergens': normalize_terms(getattr(product, 'allergens', None)),
                    })
    else:
        # Meter manager insights once per page load, not on every customer post.
        try:
            insights = services.suggest_for_manager(store, request.user)
        except services.AssistantLimitExceeded as exc:
            error = str(exc)

    context = {
        'panel_section': 'assistant',
        'answer': answer,
        'products': product_cards,
        'insights': insights,
        'error': error,
        'query': query,
        'budget': budget,
        'daily_limit': services.DAILY_LIMIT,
    }
    return render(request, 'dashboard/assistant_page.html', context)
