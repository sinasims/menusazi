"""Central role → capability map for store staff (PRD 4.3 / 4.5).

One table drives the panel decorators, the sidebar and the management API,
so hiding a link is never the only thing keeping a role out of a section.
The legacy ``staff`` role keeps its previous access; the four job roles are
deliberately narrower.
"""
from apps.tenants.models import StoreMembership

OWNER = StoreMembership.Role.OWNER
MANAGER = StoreMembership.Role.MANAGER
STAFF = StoreMembership.Role.STAFF
KITCHEN = StoreMembership.Role.KITCHEN
CASHIER = StoreMembership.Role.CASHIER
WAITER = StoreMembership.Role.WAITER
COURIER = StoreMembership.Role.COURIER

CAPABILITIES = (
    'dashboard.view',
    'menu.manage',
    'menu.admin',
    'modifiers.manage',
    'orders.view',
    'orders.status',
    'orders.kitchen_status',
    'payments.manage',
    'kitchen.view',
    'reservations.manage',
    'tables.view',
    'tables.status',
    'tables.manage',
    'delivery.manage',
    'inventory.view',
    'inventory.manage',
    'coupons.manage',
    'loyalty.manage',
    'analytics.view',
    'assistant.use',
    'staff.manage',
    'settings.manage',
    'theme.manage',
    'billing.manage',
    'domain.manage',
    'courier.self',
)

MANAGER_CAPABILITIES = {
    'dashboard.view', 'menu.manage', 'menu.admin', 'modifiers.manage', 'orders.view',
    'orders.status', 'payments.manage', 'kitchen.view', 'reservations.manage',
    'tables.view', 'tables.status', 'tables.manage', 'delivery.manage',
    'inventory.view', 'inventory.manage', 'coupons.manage', 'loyalty.manage',
    'analytics.view', 'assistant.use', 'staff.manage', 'settings.manage',
    'theme.manage',
}

# Legacy general employee — unchanged so existing demo users keep working.
STAFF_CAPABILITIES = {
    'dashboard.view', 'menu.manage', 'orders.view', 'orders.status',
    'kitchen.view', 'reservations.manage', 'tables.status', 'delivery.manage',
    'inventory.view', 'inventory.manage', 'coupons.manage', 'loyalty.manage',
    'analytics.view', 'assistant.use',
}

KITCHEN_CAPABILITIES = {
    'dashboard.view', 'orders.view', 'kitchen.view', 'inventory.view',
    'orders.kitchen_status',
}

# The kitchen moves orders forward only after the counter/manager accepts them.
KITCHEN_STATUS_TARGETS = frozenset({'preparing', 'ready'})

CASHIER_CAPABILITIES = {
    'dashboard.view', 'orders.view', 'orders.status', 'payments.manage',
    'reservations.manage', 'loyalty.manage', 'analytics.view',
}

WAITER_CAPABILITIES = {
    'dashboard.view', 'orders.view', 'orders.status', 'kitchen.view',
    'tables.view', 'tables.status', 'reservations.manage',
}

COURIER_CAPABILITIES = {'courier.self'}

ROLE_CAPABILITIES = {
    OWNER: set(CAPABILITIES),
    MANAGER: MANAGER_CAPABILITIES,
    STAFF: STAFF_CAPABILITIES,
    KITCHEN: KITCHEN_CAPABILITIES,
    CASHIER: CASHIER_CAPABILITIES,
    WAITER: WAITER_CAPABILITIES,
    COURIER: COURIER_CAPABILITIES,
}

ROLE_ORDER = (OWNER, MANAGER, STAFF, CASHIER, WAITER, KITCHEN, COURIER)

# (module, view function) → capability.  Keeping this here means existing
# ``@role_required('owner', 'manager', 'staff')`` decorators stay untouched.
VIEW_CAPABILITIES = {
    ('apps.catalog.views_dashboard', 'category_list'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'category_edit'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'category_delete'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'category_toggle'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'category_move'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'product_list'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'product_form'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'product_toggle'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'product_delete'): 'menu.manage',
    ('apps.catalog.views_dashboard', 'modifier_list'): 'modifiers.manage',
    ('apps.catalog.views_dashboard', 'modifier_edit'): 'modifiers.manage',
    ('apps.catalog.views_dashboard', 'modifier_delete'): 'modifiers.manage',
    ('apps.orders.views_dashboard', 'orders_list'): 'orders.view',
    ('apps.orders.views_dashboard', 'order_detail'): 'orders.view',
    ('apps.orders.views_dashboard', 'order_receipt'): 'orders.view',
    ('apps.orders.views_dashboard', 'kitchen_board'): 'kitchen.view',
    ('apps.orders.views_dashboard', 'order_set_status'): 'orders.status',
    ('apps.orders.views_dashboard', 'order_set_payment'): 'payments.manage',
    ('apps.orders.views_dashboard', 'reservations_list'): 'reservations.manage',
    ('apps.orders.views_dashboard', 'reservation_set_status'): 'reservations.manage',
    ('apps.orders.views_dashboard', 'order_settings'): 'settings.manage',
    ('apps.tables.views', 'table_list'): 'tables.view',
    ('apps.tables.views', 'table_delete'): 'tables.manage',
    ('apps.tables.views', 'table_set_status'): 'tables.status',
    ('apps.delivery.views', 'delivery_zone_list'): 'delivery.manage',
    ('apps.delivery.views', 'delivery_zone_create'): 'delivery.manage',
    ('apps.delivery.views', 'delivery_zone_edit'): 'delivery.manage',
    ('apps.delivery.views', 'courier_list'): 'delivery.manage',
    ('apps.delivery.views', 'courier_create'): 'delivery.manage',
    ('apps.delivery.views', 'courier_edit'): 'delivery.manage',
    ('apps.delivery.views', 'delivery_board'): 'delivery.manage',
    ('apps.inventory.views_dashboard', 'ingredient_list'): 'inventory.view',
    ('apps.inventory.views_dashboard', 'ingredient_create'): 'inventory.manage',
    ('apps.inventory.views_dashboard', 'ingredient_edit'): 'inventory.manage',
    ('apps.inventory.views_dashboard', 'movement_create'): 'inventory.manage',
    ('apps.inventory.views_dashboard', 'recipe_editor'): 'inventory.manage',
    ('apps.inventory.views_dashboard', 'report'): 'inventory.view',
    ('apps.discounts.views', 'coupon_list'): 'coupons.manage',
    ('apps.discounts.views', 'coupon_create'): 'coupons.manage',
    ('apps.discounts.views', 'coupon_edit'): 'coupons.manage',
    ('apps.discounts.views', 'coupon_toggle'): 'coupons.manage',
    ('apps.discounts.views', 'coupon_usages'): 'coupons.manage',
    ('apps.loyalty.views_dashboard', 'customer_list'): 'loyalty.manage',
    ('apps.loyalty.views_dashboard', 'customer_detail'): 'loyalty.manage',
    ('apps.loyalty.views_dashboard', 'loyalty_adjust'): 'loyalty.manage',
    ('apps.loyalty.views_dashboard', 'campaign_list'): 'loyalty.manage',
    ('apps.loyalty.views_dashboard', 'campaign_create'): 'loyalty.manage',
    ('apps.loyalty.views_dashboard', 'campaign_edit'): 'loyalty.manage',
    ('apps.loyalty.views_dashboard', 'campaign_preview'): 'loyalty.manage',
    ('apps.analytics.views_dashboard', 'analytics_report'): 'analytics.view',
    ('apps.assistant.views_dashboard', 'assistant_page'): 'assistant.use',
    ('apps.themes.views', 'theme_editor'): 'theme.manage',
    ('apps.tenants.views_dashboard', 'staff_list'): 'staff.manage',
    ('apps.tenants.views_dashboard', 'staff_edit'): 'staff.manage',
    ('apps.tenants.views_dashboard', 'about_image_upload'): 'settings.manage',
}


def can(role, capability):
    """True when this store role owns the given capability."""
    return capability in ROLE_CAPABILITIES.get(role, ())


def can_set_order_status(role, target_status):
    """Kitchen may only move accepted orders to preparing / ready."""
    if can(role, 'orders.status'):
        return True
    return (
        can(role, 'orders.kitchen_status')
        and target_status in KITCHEN_STATUS_TARGETS
    )


def roles_with(capability):
    """All roles that own a capability, in a stable display order."""
    return tuple(role for role in ROLE_ORDER if can(role, capability))


def capabilities_for(role):
    return frozenset(ROLE_CAPABILITIES.get(role, ()))


def capability_for_view(view):
    return VIEW_CAPABILITIES.get((
        getattr(view, '__module__', ''), getattr(view, '__name__', ''),
    ))
