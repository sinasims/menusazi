from django.urls import path

from . import views

app_name = 'blog'

urlpatterns = [
    path('', views.post_list, name='list'),
    # <str:slug> (not <slug:slug>): slugs are allow_unicode so Persian titles
    # produce Persian addresses, which the ASCII-only slug converter rejects.
    path('<str:slug>/', views.post_detail, name='detail'),
]
