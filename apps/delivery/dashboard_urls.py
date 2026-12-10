from django.urls import path

from . import views

urlpatterns = [
    path('', views.delivery_board, name='delivery_board'),
    path('zones/', views.delivery_zone_list, name='delivery_zone_list'),
    path('zones/create/', views.delivery_zone_create, name='delivery_zone_create'),
    path('zones/<int:zone_id>/edit/', views.delivery_zone_edit, name='delivery_zone_edit'),
    path('couriers/', views.courier_list, name='courier_list'),
    path('couriers/create/', views.courier_create, name='courier_create'),
    path('couriers/<int:courier_id>/edit/', views.courier_edit, name='courier_edit'),
]
