from django.urls import path

from . import views_dashboard

urlpatterns = [
    path('', views_dashboard.orders_list, name='order_list'),
    path('kitchen/', views_dashboard.kitchen_board, name='kitchen_board'),
    path('<int:order_id>/receipt/', views_dashboard.order_receipt, name='order_receipt'),
    path('<int:order_id>/', views_dashboard.order_detail, name='order_detail'),
    path('<int:order_id>/status/', views_dashboard.order_set_status, name='order_set_status'),
    path('<int:order_id>/payment/', views_dashboard.order_set_payment, name='order_set_payment'),
    path('reservations/', views_dashboard.reservations_list, name='reservation_list'),
    path('reservations/<int:reservation_id>/status/',
         views_dashboard.reservation_set_status, name='reservation_set_status'),
    path('settings/', views_dashboard.order_settings, name='order_settings'),
]
