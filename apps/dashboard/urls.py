from django.urls import include, path

from . import views

urlpatterns = [
    path('', views.overview, name='dashboard'),
    # Staff / domain / store settings (from apps.tenants)
    path('', include('apps.tenants.dashboard_urls')),
    # Menu management (from apps.catalog)
    path('menu/', include('apps.catalog.dashboard_urls')),
    # Tables & QR (from apps.tables)
    path('tables/', include('apps.tables.dashboard_urls')),
    # Orders, reservations & ordering settings (from apps.orders)
    path('orders/', include('apps.orders.dashboard_urls')),
    # Theme / appearance (from apps.themes)
    path('theme/', include('apps.themes.dashboard_urls')),
    # Subscription & billing (shared with /billing/ at the root)
    path('billing/', include('apps.subscriptions.urls')),
    # PRD 13–21 operations modules
    path('inventory/', include('apps.inventory.dashboard_urls')),
    path('discounts/', include('apps.discounts.dashboard_urls')),
    path('delivery/', include('apps.delivery.dashboard_urls')),
    path('loyalty/', include('apps.loyalty.dashboard_urls')),
    path('', include('apps.analytics.dashboard_urls')),
    path('', include('apps.assistant.dashboard_urls')),
]
