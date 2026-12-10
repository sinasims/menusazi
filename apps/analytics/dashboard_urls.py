from django.urls import path

from . import views_dashboard as views

urlpatterns = [
    path('analytics/', views.analytics_report, name='analytics_report'),
]
