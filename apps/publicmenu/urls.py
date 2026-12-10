from django.urls import include, path

from . import account_views, views
from apps.core import views as core_views

urlpatterns = [
    path('', views.menu_view, name='menu_page'),
    # The slug is captured by the parent URLconf (m/<slug>/).
    # The view gets the store from request.tenant (set by middleware).
    path('site.webmanifest', core_views.store_webmanifest, name='store_webmanifest'),
    path('about/', views.about_view, name='menu_about'),
    # Public review list for the «همهٔ نظرات» dialog (GET JSON, tenant-scoped).
    path('product/<int:product_id>/reviews/', views.product_reviews_view,
         name='menu_product_reviews'),
    # Customer account (OTP session) — same tenant URL, no staff login.
    path('login/', account_views.customer_login, name='customer_login'),
    path('verify/', account_views.customer_verify, name='customer_verify'),
    path('logout/', account_views.customer_logout, name='customer_logout'),
    path('account/', account_views.customer_account, name='customer_account'),
    path('account/name/', account_views.customer_update_name, name='customer_update_name'),
    path('account/address/add/', account_views.customer_address_add, name='customer_address_add'),
    path('account/address/<int:pk>/edit/', account_views.customer_address_edit, name='customer_address_edit'),
    path('account/address/<int:pk>/default/', account_views.customer_address_default,
         name='customer_address_default'),
    path('account/address/<int:pk>/delete/', account_views.customer_address_delete,
         name='customer_address_delete'),
    # Ordering, payment callback and reservations live under the same tenant URL.
    path('', include('apps.orders.public_urls')),
]
