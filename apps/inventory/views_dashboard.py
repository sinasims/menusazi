"""Inventory management views for the store panel (PRD §14)."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from apps.audit.services import log_action
from apps.dashboard.decorators import role_required, store_panel_required

from .forms import IngredientForm, RecipeItemInlineFormSet, StockMovementForm
from .models import Ingredient, StockMovement
from .services import InventoryError, low_stock, record_movement

PANEL_SECTION = 'inventory'


@store_panel_required
@role_required('owner', 'manager', 'staff')
def ingredient_list(request):
    store = request.panel_store
    return render(request, 'inventory/ingredient_list.html', {
        'ingredients': store.ingredients.all(),
        'low_stock_items': low_stock(store),
        'products': store.products.all(),
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def ingredient_create(request):
    store = request.panel_store
    if request.method == 'POST':
        form = IngredientForm(request.POST, store=store)
        if form.is_valid():
            ingredient = form.save(commit=False)
            ingredient.store = store
            ingredient.save()
            log_action(
                action='inventory.ingredient.created', request=request, store=store,
                object_type='Ingredient', object_id=ingredient.pk,
                data={'name': ingredient.name},
            )
            messages.success(request, 'ماده اولیه اضافه شد.')
            return redirect('inventory_ingredient_list')
    else:
        form = IngredientForm(store=store)

    return render(request, 'inventory/ingredient_form.html', {
        'form': form,
        'ingredient': None,
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def ingredient_edit(request, ingredient_id):
    store = request.panel_store
    ingredient = get_object_or_404(store.ingredients, pk=ingredient_id)
    if request.method == 'POST':
        form = IngredientForm(request.POST, instance=ingredient, store=store)
        if form.is_valid():
            form.save()
            log_action(
                action='inventory.ingredient.updated', request=request, store=store,
                object_type='Ingredient', object_id=ingredient.pk,
            )
            messages.success(request, 'ماده اولیه ویرایش شد.')
            return redirect('inventory_ingredient_list')
    else:
        form = IngredientForm(instance=ingredient, store=store)

    return render(request, 'inventory/ingredient_form.html', {
        'form': form,
        'ingredient': ingredient,
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def movement_create(request):
    store = request.panel_store
    if request.method == 'POST':
        form = StockMovementForm(request.POST, store=store)
        if form.is_valid():
            try:
                movement = record_movement(
                    store,
                    form.cleaned_data['ingredient'],
                    form.cleaned_data['kind'],
                    form.cleaned_data['quantity'],
                    note=form.cleaned_data.get('note', ''),
                    user=request.user,
                )
            except InventoryError as exc:
                form.add_error(None, str(exc))
            else:
                log_action(
                    action='inventory.movement.created', request=request, store=store,
                    object_type='StockMovement', object_id=movement.pk,
                    data={'kind': movement.kind, 'quantity': str(movement.quantity)},
                )
                messages.success(request, 'حرکت موجودی ثبت شد.')
                return redirect('inventory_ingredient_list')
    else:
        initial = {}
        ingredient_id = (request.GET.get('ingredient') or '').strip()
        kind_value = (request.GET.get('kind') or '').strip()
        if ingredient_id.isdigit():
            initial['ingredient'] = int(ingredient_id)
        if kind_value in StockMovement.Kind.values:
            initial['kind'] = kind_value
        form = StockMovementForm(store=store, initial=initial)

    return render(request, 'inventory/movement_form.html', {
        'form': form,
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def recipe_editor(request, product_id):
    store = request.panel_store
    product = get_object_or_404(store.products, pk=product_id)
    if request.method == 'POST':
        formset = RecipeItemInlineFormSet(
            request.POST, instance=product, prefix='recipe',
            form_kwargs={'store': store},
        )
        if formset.is_valid():
            with transaction.atomic():
                formset.save()
            log_action(
                action='inventory.recipe.updated', request=request, store=store,
                object_type='Product', object_id=product.pk,
                data={'product': product.name},
            )
            messages.success(request, f'دستور پخت «{product.name}» ذخیره شد.')
            return redirect('inventory_recipe_edit', product_id=product.pk)
    else:
        formset = RecipeItemInlineFormSet(
            instance=product, prefix='recipe', form_kwargs={'store': store},
        )

    return render(request, 'inventory/recipe_form.html', {
        'product': product,
        'products': store.products.all(),
        'formset': formset,
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def report(request):
    store = request.panel_store
    movements = store.stock_movements.select_related('ingredient', 'created_by')

    ingredient_id = (request.GET.get('ingredient') or '').strip()
    kind = (request.GET.get('kind') or '').strip()
    if ingredient_id.isdigit():
        movements = movements.filter(ingredient_id=int(ingredient_id))
    if kind in StockMovement.Kind.values:
        movements = movements.filter(kind=kind)

    waste_movements = store.stock_movements.filter(kind=StockMovement.Kind.WASTE)
    waste_total = sum(abs(m.quantity) for m in waste_movements)
    waste_count = waste_movements.count()

    return render(request, 'inventory/report.html', {
        'movements': movements.order_by('-created_at', '-pk')[:100],
        'ingredients': store.ingredients.all(),
        'kinds': StockMovement.Kind.choices,
        'selected_ingredient': ingredient_id,
        'selected_kind': kind,
        'waste_total': waste_total,
        'waste_count': waste_count,
        'panel_section': PANEL_SECTION,
    })
