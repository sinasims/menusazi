from django.urls import path

from . import views_dashboard as views

urlpatterns = [
    path('assistant/', views.assistant_page, name='assistant_page'),
]
