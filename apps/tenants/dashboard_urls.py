from django.urls import path

from . import views_dashboard as views

urlpatterns = [
    path('staff/', views.staff_list, name='staff_list'),
    path('staff/<int:membership_id>/edit/', views.staff_edit, name='staff_edit'),
    path('staff/<int:membership_id>/role/', views.staff_change_role, name='staff_change_role'),
    path('staff/<int:membership_id>/remove/', views.staff_remove, name='staff_remove'),
    path('shifts/', views.shift_list, name='staff_shifts'),
    path('shifts/new/', views.shift_create, name='staff_shift_create'),
    path('profile/', views.profile_edit, name='profile_edit'),
    path('domain/', views.domain_list, name='domain_list'),
    path('domain/<int:domain_id>/verify/', views.domain_verify, name='domain_verify'),
    path('domain/<int:domain_id>/remove/', views.domain_delete, name='domain_delete'),
    path('settings/', views.store_settings, name='store_settings'),
    path('settings/about-image/', views.about_image_upload, name='about_image_upload'),
    path('notifications/', views.notification_settings, name='notification_settings'),
]
