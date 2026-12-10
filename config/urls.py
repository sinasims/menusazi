"""Root URL configuration.

Route order matters: platform routes first, then the path-based tenant menu
fallback (``/m/<slug>/``), and finally the home view which renders the
landing page — or the store menu when the request arrives on a tenant
subdomain.
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path


class SuperuserOnlyAdminSite(admin.AdminSite):
    """Admin site that only allows superusers to log in."""

    site_header = 'منوسازی — مدیریت پلتفرم'
    site_title = 'پنل مدیریت'
    index_title = 'مدیریت سامانه'

    def has_permission(self, request):
        """Only superusers can access the admin."""
        return request.user.is_active and request.user.is_superuser


# Create a superuser-only admin site and register all models from the default admin
_superuser_admin = SuperuserOnlyAdminSite()
# Copy all registered models from the default admin site
for model, model_admin in admin.site._registry.items():
    _superuser_admin.register(model, model_admin.__class__)

# Replace the default admin site
admin.site = _superuser_admin

urlpatterns = [
    path('django-admin/', admin.site.urls),
    path('manage/', include('apps.platform.urls')),
    path('api/v1/', include('apps.api.urls')),
    path('auth/', include('apps.accounts.urls')),
    path('register/', include('apps.tenants.urls')),
    path('billing/', include('apps.subscriptions.urls')),
    path('dashboard/', include('apps.dashboard.urls')),
    # Couriers get a minimal assigned-orders page (PRD 13).
    path('courier/', include('apps.delivery.courier_urls')),
    # Path-based tenant resolution (development / preview fallback).
    path('m/<slug>/', include('apps.publicmenu.urls')),
    path('blog/', include('apps.blog.urls')),
    path('', include('apps.core.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
