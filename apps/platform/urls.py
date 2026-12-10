from django.urls import path

from apps.blog import views as blog_views

from . import views

urlpatterns = [
    path('', views.overview, name='platform_home'),
    path('stores/', views.store_list, name='platform_stores'),
    path('stores/<int:store_id>/', views.store_detail, name='platform_store_detail'),
    path('stores/<int:store_id>/action/', views.store_action, name='platform_store_action'),
    path('plans/', views.plan_list, name='platform_plans'),
    path('plans/new/', views.plan_edit, name='platform_plan_new'),
    path('plans/<int:plan_id>/', views.plan_edit, name='platform_plan_edit'),
    path('domains/', views.domain_list, name='platform_domains'),
    path('domains/<int:domain_id>/verify/', views.domain_verify_manual, name='platform_domain_verify'),
    path('transactions/', views.transaction_list, name='platform_transactions'),
    path('blog/', views.blog_list, name='platform_blog_list'),
    path('blog/new/', views.blog_edit, name='platform_blog_new'),
    path('blog/upload-image/', blog_views.upload_image, name='platform_blog_upload_image'),
    path('blog/<int:post_id>/', views.blog_edit, name='platform_blog_edit'),
]
