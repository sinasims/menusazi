from apps.dashboard.permissions import CAPABILITIES, can


def current_store(request):
    """Expose the resolved tenant (or its panel counterpart) to templates."""
    store = getattr(request, 'tenant', None)
    if store is None:
        store = getattr(request, 'panel_store', None)
    context = {
        'store': store,
        'tenant_missing': getattr(request, 'tenant_missing', False),
        'panel_store': getattr(request, 'panel_store', None),
        'panel_membership': getattr(request, 'panel_membership', None),
    }
    membership = getattr(request, 'panel_membership', None)
    if membership is not None:
        context['panel_memberships'] = (
            request.user.store_memberships.select_related('store')
            .filter(status='active')
            .exclude(store__status='archived')
        )
        context['panel_can'] = {
            name.replace('.', '_'): can(membership.role, name)
            for name in CAPABILITIES
        }
        context['panel_courier_here'] = request.user.courier_profiles.filter(
            store=membership.store, is_active=True,
        ).exists()
    return context
