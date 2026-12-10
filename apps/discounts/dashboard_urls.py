from django.urls import path

from . import views

urlpatterns = [
    path('coupons/', views.coupon_list, name='coupon_list'),
    path('coupons/new/', views.coupon_create, name='coupon_create'),
    path('coupons/usages/', views.coupon_usages, name='coupon_usages'),
    path('coupons/<int:coupon_id>/edit/', views.coupon_edit, name='coupon_edit'),
    path('coupons/<int:coupon_id>/toggle/', views.coupon_toggle, name='coupon_toggle'),
]
