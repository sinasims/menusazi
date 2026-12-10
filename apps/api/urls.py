from django.urls import path

from . import views

urlpatterns = [
    # auth
    path('auth/otp/request/', views.OTPRequestView.as_view(), name='api_otp_request'),
    path('auth/otp/verify/', views.OTPVerifyView.as_view(), name='api_otp_verify'),
    path('auth/logout/', views.LogoutView.as_view(), name='api_logout'),
    path('auth/me/', views.MeView.as_view(), name='api_me'),
    # current tenant (subdomain / path resolved)
    path('store/', views.StoreView.as_view(), name='api_store'),
    path('store/theme/', views.ThemeView.as_view(), name='api_theme'),
    path('catalog/categories/', views.CategoryListView.as_view(), name='api_categories'),
    path('catalog/products/', views.ProductListView.as_view(), name='api_products'),
    path('catalog/products/<int:pk>/', views.ProductDetailView.as_view(), name='api_product_detail'),
    # orders, payments, reservations (PRD 24.3)
    path('orders/', views.OrderCreateView.as_view(), name='api_order_create'),
    path('orders/<uuid:token>/', views.OrderDetailView.as_view(), name='api_order_detail'),
    path('orders/<uuid:token>/status/', views.OrderStatusView.as_view(), name='api_order_status'),
    path('orders/<uuid:token>/cancel/', views.OrderCancelView.as_view(), name='api_order_cancel'),
    path('payments/<uuid:token>/start/', views.PaymentStartView.as_view(), name='api_payment_start'),
    path('payments/<uuid:token>/status/', views.PaymentStatusView.as_view(), name='api_payment_status'),
    path('reservations/', views.ReservationCreateView.as_view(), name='api_reservation_create'),
    # loyalty redemption (OTP verified)
    path('loyalty/otp/request/', views.LoyaltyOtpRequestView.as_view(), name='api_loyalty_otp'),
    path('loyalty/redeem/', views.LoyaltyRedeemView.as_view(), name='api_loyalty_redeem'),
    # management (PRD 24.4)
    path('management/orders/', views.ManagementOrdersView.as_view(), name='api_manage_orders'),
    path('management/orders/<int:pk>/status/', views.ManagementOrderStatusView.as_view(),
         name='api_manage_order_status'),
    path('management/products/', views.ManagementProductsView.as_view(), name='api_manage_products'),
    path('management/products/<int:pk>/', views.ManagementProductDetailView.as_view(),
         name='api_manage_product_detail'),
    path('management/tables/', views.ManagementTablesView.as_view(), name='api_manage_tables'),
    path('management/reservations/', views.ManagementReservationsView.as_view(),
         name='api_manage_reservations'),
    path('management/reservations/<int:pk>/status/', views.ManagementReservationStatusView.as_view(),
         name='api_manage_reservation_status'),
    path('management/deliveries/', views.ManagementDeliveriesView.as_view(),
         name='api_manage_deliveries'),
    path('management/deliveries/<int:pk>/assign/', views.ManagementDeliveryAssignView.as_view(),
         name='api_manage_delivery_assign'),
    path('management/deliveries/<int:pk>/status/', views.ManagementDeliveryStatusView.as_view(),
         name='api_manage_delivery_status'),
    path('management/delivery-options/', views.ManagementDeliveryOptionsView.as_view(),
         name='api_manage_delivery_options'),
    path('management/settings/', views.ManagementSettingsView.as_view(), name='api_manage_settings'),
    path('management/reports/', views.ManagementReportView.as_view(), name='api_manage_reports'),
    path('management/assistant/', views.ManagementAssistantView.as_view(), name='api_manage_assistant'),
]
