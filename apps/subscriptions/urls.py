from django.urls import path

from . import views

urlpatterns = [
    path('', views.billing_overview, name='billing_overview'),
    path('start/', views.billing_start, name='billing_start'),
    path('select/<slug:plan_slug>/', views.select_plan, name='select_plan'),
    path('attempt/<int:attempt_id>/recheck/', views.billing_recheck, name='billing_recheck'),
    path('callback/', views.billing_callback, name='billing_callback'),
    path('invoice/<int:invoice_id>/', views.billing_receipt, name='billing_receipt'),
]
