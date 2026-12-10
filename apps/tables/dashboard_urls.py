from django.urls import path

from . import views

urlpatterns = [
    path('', views.table_list, name='table_list'),
    path('<int:table_id>/delete/', views.table_delete, name='table_delete'),
    path('<int:table_id>/status/', views.table_set_status, name='table_set_status'),
    path('<int:table_id>/qr.png', views.qr_download, name='qr_download'),
    path('print/', views.qr_print, name='qr_print'),
]
