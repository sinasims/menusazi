from django.urls import path

from . import views

urlpatterns = [
    path('', views.theme_editor, name='theme_editor'),
    path('preset/<int:preset_id>/', views.theme_apply_preset, name='theme_apply_preset'),
    path('move/', views.theme_move_section, name='theme_move_section'),
]
