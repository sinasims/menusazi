"""Access control for the store panel.

``store_panel_required`` resolves which store the panel is showing:
1. explicit ``?store=<slug>`` switch (membership is always verified),
2. the store kept in the session,
3. the tenant subdomain the request came from,
4. the user's first membership (owner role preferred).

A login alone never grants access — an ACTIVE membership is required.
"""
import functools

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from apps.dashboard.permissions import can as role_can, capability_for_view
from apps.tenants.models import Store, StoreMembership


def _resolve_membership(request):
    user = request.user
    memberships = user.store_memberships.select_related('store').filter(
        status=StoreMembership.Status.ACTIVE,
    ).exclude(store__status=Store.Status.ARCHIVED)

    wanted = request.GET.get('store') or request.POST.get('store')
    if wanted:
        match = memberships.filter(store__slug=wanted).first()
        if match:
            request.session['current_store'] = match.store_id
            return match

    session_store = request.session.get('current_store')
    if session_store:
        match = memberships.filter(store_id=session_store).first()
        if match:
            return match

    tenant = getattr(request, 'tenant', None)
    if tenant is not None:
        match = memberships.filter(store_id=tenant.pk).first()
        if match:
            return match

    owner_membership = memberships.filter(role=StoreMembership.Role.OWNER).first()
    if owner_membership is not None:
        return owner_membership
    # Couriers come last: a user with both a job role and a courier profile
    # keeps using the full panel instead of being bounced to /courier/.
    for job in ('manager', 'staff', 'cashier', 'waiter', 'kitchen', 'courier'):
        match = memberships.filter(role=job).first()
        if match is not None:
            return match
    return memberships.first()


def store_panel_required(view):
    @login_required
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        membership = _resolve_membership(request)
        if membership is None:
            # No store yet → send the owner-to-be to the wizard.
            return redirect('/register/')
        if membership.status != StoreMembership.Status.ACTIVE:
            raise PermissionDenied('دسترسی شما به این فروشگاه غیرفعال شده است.')
        request.panel_membership = membership
        request.panel_store = membership.store
        request.session['current_store'] = membership.store_id
        if membership.role == StoreMembership.Role.COURIER:
            # A courier has no store panel; only their assigned deliveries.
            return redirect('/courier/')
        return view(request, *args, **kwargs)

    return wrapper


def role_required(*roles):
    """Run the view only for the given membership roles (store_panel_required must be outer)."""

    def decorator(view):
        @functools.wraps(view)
        def wrapper(request, *args, **kwargs):
            membership = getattr(request, 'panel_membership', None)
            if membership is None:
                raise PermissionDenied
            if membership.role not in roles:
                capability = capability_for_view(view)
                if (
                    capability
                    and roles != (StoreMembership.Role.OWNER,)
                    and role_can(membership.role, capability)
                ):
                    return view(request, *args, **kwargs)
                raise PermissionDenied('دسترسی ندارید؛ مجوز دیدن این بخش را ندارید.')
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def owner_required(view):
    """Owner-only shortcut (billing, domain, staff management)."""
    return store_panel_required(role_required(StoreMembership.Role.OWNER)(view))
