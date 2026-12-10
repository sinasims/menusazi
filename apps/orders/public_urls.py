from django.urls import path

from . import views

# Included from apps.publicmenu.urls, so every route is already prefixed
# with /m/<slug>/ and request.tenant is resolved by middleware.
urlpatterns = [
    path('order/', views.order_create, name='orders_public_create'),
    path('order/coupon/validate/', views.validate_coupon, name='orders_public_validate_coupon'),
    path('stock/', views.stock_check, name='orders_public_stock'),
    path('order/<uuid:token>/status/', views.order_status, name='orders_public_status'),
    path('order/<uuid:token>/receipt/', views.order_receipt, name='orders_public_receipt'),
    path('order/<uuid:token>/review/', views.order_review, name='orders_public_review'),
    path('order/<uuid:token>/pay/start/', views.start_payment, name='orders_public_start_pay'),
    path('pay/<uuid:token>/', views.pay_callback, name='orders_pay_callback'),
    path('order/<uuid:token>/pay/recheck/', views.recheck_payment, name='orders_pay_recheck'),
    path('reserve/', views.reservation_create, name='orders_public_reserve'),
]
