from django.urls import path

from . import views_dashboard as views

urlpatterns = [
    path('ingredients/', views.ingredient_list, name='inventory_ingredient_list'),
    path('ingredients/new/', views.ingredient_create, name='inventory_ingredient_create'),
    path('ingredients/<int:ingredient_id>/edit/', views.ingredient_edit, name='inventory_ingredient_edit'),
    path('movements/new/', views.movement_create, name='inventory_movement_create'),
    path('recipes/<int:product_id>/', views.recipe_editor, name='inventory_recipe_edit'),
    path('report/', views.report, name='inventory_report'),
]
