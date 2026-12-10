"""Tenant + capability permissions shared by every management API endpoint."""
from rest_framework.permissions import BasePermission

from apps.dashboard.permissions import can as role_can

ROLE_RANK = {
    'courier': 0, 'kitchen': 1, 'cashier': 1, 'waiter': 1,
    'staff': 1, 'manager': 2, 'owner': 3,
}

# Endpoint → single source of truth in the dashboard capability table.
VIEW_CAPABILITIES = {
    'ManagementOrdersView': 'orders.view',
    'ManagementOrderStatusView': ('orders.status', 'orders.kitchen_status'),
    'ManagementProductsView': 'menu.admin',
    'ManagementProductDetailView': 'menu.admin',
    'ManagementTablesView': 'tables.status',
    'ManagementReservationsView': 'reservations.manage',
    'ManagementReservationStatusView': 'reservations.manage',
    'ManagementDeliveriesView': 'delivery.manage',
    'ManagementDeliveryAssignView': 'delivery.manage',
    'ManagementDeliveryStatusView': 'delivery.manage',
    'ManagementDeliveryOptionsView': 'delivery.manage',
    'ManagementSettingsView': 'settings.manage',
    'ManagementReportView': 'analytics.view',
    'ManagementAssistantView': 'assistant.use',
}


def active_membership(request):
    """Return the caller's active membership for the resolved tenant."""
    store = getattr(request, 'tenant', None)
    user = getattr(request, 'user', None)
    if store is None or user is None or not user.is_authenticated:
        return None
    return store.memberships.filter(user=user, status='active').first()


def can_manage(request, minimum_role='staff', view=None):
    """Owners outrank managers, managers outrank staff; job roles use capabilities."""
    if getattr(request.user, 'is_staff', False) and request.user.is_superuser:
        return True
    membership = active_membership(request)
    if membership is None:
        return False
    capability = getattr(view, 'required_capability', None) if view is not None else None
    if capability is None and view is not None:
        capability = VIEW_CAPABILITIES.get(type(view).__name__)
    if capability:
        capabilities = (capability,) if isinstance(capability, str) else capability
        return any(role_can(membership.role, c) for c in capabilities)
    return ROLE_RANK.get(membership.role, 0) >= ROLE_RANK.get(minimum_role, 1)


class IsStoreMember(BasePermission):
    """Authenticated member of the current store, with optional role floor."""

    def has_permission(self, request, view):
        return can_manage(request, getattr(view, 'minimum_role', 'staff'), view=view)
