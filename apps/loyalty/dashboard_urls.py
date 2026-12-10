"""URLs for the loyalty section. Include from the store panel URLconf."""
from django.urls import path

from . import views_dashboard

urlpatterns = [
    path('customers/', views_dashboard.customer_list, name='loyalty_customer_list'),
    path('customers/<int:profile_id>/',
         views_dashboard.customer_detail, name='loyalty_customer_detail'),
    path('customers/<int:profile_id>/adjust/',
         views_dashboard.loyalty_adjust, name='loyalty_adjust'),
    path('campaigns/', views_dashboard.campaign_list, name='campaign_list'),
    path('campaigns/new/', views_dashboard.campaign_create, name='campaign_create'),
    path('campaigns/<int:campaign_id>/edit/',
         views_dashboard.campaign_edit, name='campaign_edit'),
    path('campaigns/<int:campaign_id>/preview/',
         views_dashboard.campaign_preview, name='campaign_preview'),
]
