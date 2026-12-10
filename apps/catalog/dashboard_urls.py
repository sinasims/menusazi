from django.urls import path

from . import views_dashboard as views

urlpatterns = [
    # categories
    path('categories/', views.category_list, name='category_list'),
    path('categories/<int:category_id>/edit/', views.category_edit, name='category_edit'),
    path('categories/<int:category_id>/delete/', views.category_delete, name='category_delete'),
    path('categories/<int:category_id>/toggle/', views.category_toggle, name='category_toggle'),
    path('categories/<int:category_id>/move/<str:direction>/', views.category_move, name='category_move'),
    # products
    path('products/', views.product_list, name='product_list'),
    path('products/new/', views.product_form, name='product_new'),
    path('products/<int:product_id>/edit/', views.product_form, name='product_edit'),
    path('products/<int:product_id>/toggle/', views.product_toggle, name='product_toggle'),
    path('products/<int:product_id>/delete/', views.product_delete, name='product_delete'),
    # modifier groups
    path('modifiers/', views.modifier_list, name='modifier_list'),
    path('modifiers/<int:group_id>/', views.modifier_edit, name='modifier_edit'),
    path('modifiers/<int:group_id>/delete/', views.modifier_delete, name='modifier_delete'),
    # reviews
    path('reviews/', views.review_list, name='catalog_review_list'),
    path('reviews/<int:review_id>/toggle/', views.review_set_visibility, name='catalog_review_toggle'),
]
