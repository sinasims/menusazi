from django.urls import path

from . import views

urlpatterns = [
    path('', views.register_wizard, name='register_start'),
]
