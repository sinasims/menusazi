"""Standalone courier app URLs — outside the store panel, no role required."""
from django.urls import path

from . import views

urlpatterns = [
    path('', views.courier_orders, name='courier_orders'),
]
