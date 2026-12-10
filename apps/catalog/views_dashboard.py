"""Menu management views for the store panel."""
from django.contrib import messages
from django.db import transaction
from django.db.models import Avg, Count
from django.shortcuts import get_object_or_404, redirect, render

from apps.dashboard.pagination import PER_PAGE_CHOICES, paginate_queryset
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.catalog.reviews import product_ratings
from apps.dashboard.decorators import role_required, store_panel_required
from apps.subscriptions.services import LimitExceeded, check_limit

from .forms import (
    CategoryForm,
    ModifierGroupForm,
    ModifierOptionInlineFormSet,
    ProductForm,
    VariantInlineFormSet,
)
from .models import Category, ModifierGroup, Product, ProductReview


def _toggle(model, obj, field, request):
    setattr(obj, field, not getattr(obj, field))
    obj.save(update_fields=[field, 'updated_at'] if hasattr(obj, 'updated_at') else [field])
    return obj


# --------------------------------------------------------------------------- #
# Categories
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager', 'staff')
def category_list(request):
    store = request.panel_store
    if request.method == 'POST':
        form = CategoryForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                check_limit(store, 'categories')
            except LimitExceeded as exc:
                messages.error(request, exc.message)
            else:
                category = form.save(commit=False)
                category.store = store
                category.save()
                log_action(
                    action='catalog.category.created', request=request, store=store,
                    object_type='Category', object_id=category.pk, data={'name': category.name},
                )
                messages.success(request, 'دسته‌بندی اضافه شد.')
                return redirect('category_list')
    else:
        form = CategoryForm()

    return render(
        request,
        'dashboard/categories.html',
        {
            'form': form,
            'categories': store.categories.all(),
            'panel_section': 'categories',
        },
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
def category_edit(request, category_id):
    store = request.panel_store
    category = get_object_or_404(store.categories, pk=category_id)
    if request.method == 'POST':
        form = CategoryForm(request.POST, request.FILES, instance=category)
        if form.is_valid():
            form.save()
            log_action(
                action='catalog.category.updated', request=request, store=store,
                object_type='Category', object_id=category.pk,
            )
            messages.success(request, 'دسته‌بندی ویرایش شد.')
            return redirect('category_list')
    else:
        form = CategoryForm(instance=category)
    return render(
        request,
        'dashboard/category_form.html',
        {'form': form, 'category': category, 'panel_section': 'categories'},
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def category_delete(request, category_id):
    store = request.panel_store
    category = get_object_or_404(store.categories, pk=category_id)
    count = category.products.count()
    category.delete()
    log_action(
        action='catalog.category.deleted', request=request, store=store,
        object_type='Category', object_id=category_id,
    )
    messages.success(
        request,
        'دسته‌بندی حذف شد.'
        + (f' {count} محصول بدون دسته‌بندی شد.' if count else ''),
    )
    return redirect('category_list')


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def category_toggle(request, category_id):
    store = request.panel_store
    category = get_object_or_404(store.categories, pk=category_id)
    _toggle(Category, category, 'is_active', request)
    state = 'فعال' if category.is_active else 'غیرفعال'
    messages.success(request, f'دسته‌بندی {state} شد.')
    return redirect('category_list')


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def category_move(request, category_id, direction):
    store = request.panel_store
    category = get_object_or_404(store.categories, pk=category_id)
    categories_qs = store.categories.all()
    page_obj, page_links, per_page = paginate_queryset(categories_qs, request, 20)
    categories = list(page_obj)
    index = categories.index(category)
    target = index - 1 if direction == 'up' else index + 1
    if 0 <= target < len(categories):
        other = categories[target]
        category.sort, other.sort = other.sort, category.sort
        Category.objects.bulk_update([category, other], ['sort'])
    return redirect('category_list')


# --------------------------------------------------------------------------- #
# Products
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager', 'staff')
def product_list(request):
    store = request.panel_store
    products = store.products.select_related('category').order_by('sort', 'name')
    query = (request.GET.get('q') or '').strip()
    if query:
        products = products.filter(name__icontains=query)

    return render(
        request,
        'dashboard/products.html',
        {
            'products': products,
            'query': query,
            'panel_section': 'products',
        },
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
def product_form(request, product_id=None):
    store = request.panel_store
    product = None
    if product_id is not None:
        product = get_object_or_404(store.products, pk=product_id)

    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES, instance=product, store=store)
        variant_formset = VariantInlineFormSet(
            request.POST, request.FILES, instance=product or Product(store=store),
            prefix='variants',
        )
        if form.is_valid() and variant_formset.is_valid():
            if product is None:
                try:
                    check_limit(store, 'products')
                except LimitExceeded as exc:
                    messages.error(request, exc.message)
                    return redirect('product_list')
            with transaction.atomic():
                saved = form.save()
                variant_formset.instance = saved
                variant_formset.save()
            log_action(
                action='catalog.product.created' if product is None else 'catalog.product.updated',
                request=request, store=store,
                object_type='Product', object_id=saved.pk, data={'name': saved.name},
            )
            messages.success(request, 'محصول ذخیره شد.')
            return redirect('product_list')
    else:
        form = ProductForm(instance=product, store=store)
        variant_formset = VariantInlineFormSet(
            instance=product or Product(store=store), prefix='variants',
        )

    return render(
        request,
        'dashboard/product_form.html',
        {
            'form': form,
            'variant_formset': variant_formset,
            'product': product,
            'panel_section': 'products',
        },
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def product_toggle(request, product_id):
    store = request.panel_store
    product = get_object_or_404(store.products, pk=product_id)
    product.is_published = not product.is_published
    product.save(update_fields=['is_published', 'updated_at'])
    log_action(
        action='catalog.product.toggled', request=request, store=store,
        object_type='Product', object_id=product.pk,
        data={'is_published': product.is_published},
    )
    state = 'منتشر' if product.is_published else 'پیش‌نویس'
    messages.success(request, f'محصول {state} شد.')
    return redirect('product_list')


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def product_delete(request, product_id):
    store = request.panel_store
    product = get_object_or_404(store.products, pk=product_id)
    name = product.name
    product.delete()
    log_action(
        action='catalog.product.deleted', request=request, store=store,
        object_type='Product', object_id=product_id, data={'name': name},
    )
    messages.success(request, 'محصول حذف شد.')
    return redirect('product_list')


# --------------------------------------------------------------------------- #
# Modifier groups
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager')
def modifier_list(request):
    store = request.panel_store
    if request.method == 'POST':
        form = ModifierGroupForm(request.POST)
        if form.is_valid():
            group = form.save(commit=False)
            group.store = store
            group.save()
            messages.success(request, 'گروه افزودنی ساخته شد؛ حالا گزینه‌هایش را اضافه کنید.')
            return redirect('modifier_edit', group_id=group.pk)
    else:
        form = ModifierGroupForm()

    return render(
        request,
        'dashboard/modifiers.html',
        {
            'form': form,
            'groups': store.modifier_groups.prefetch_related('options'),
            'panel_section': 'modifiers',
        },
    )


@store_panel_required
@role_required('owner', 'manager')
def modifier_edit(request, group_id):
    store = request.panel_store
    group = get_object_or_404(store.modifier_groups, pk=group_id)
    if request.method == 'POST':
        form = ModifierGroupForm(request.POST, instance=group)
        option_formset = ModifierOptionInlineFormSet(
            request.POST, instance=group, prefix='options',
        )
        if form.is_valid() and option_formset.is_valid():
            form.save()
            option_formset.save()
            messages.success(request, 'گروه افزودنی ذخیره شد.')
            return redirect('modifier_list')
    else:
        form = ModifierGroupForm(instance=group)
        option_formset = ModifierOptionInlineFormSet(instance=group, prefix='options')

    return render(
        request,
        'dashboard/modifier_form.html',
        {
            'form': form,
            'option_formset': option_formset,
            'group': group,
            'panel_section': 'modifiers',
        },
    )


@store_panel_required
@role_required('owner', 'manager')
@require_POST
def modifier_delete(request, group_id):
    store = request.panel_store
    group = get_object_or_404(store.modifier_groups, pk=group_id)
    group.delete()
    messages.success(request, 'گروه افزودنی حذف شد.')
    return redirect('modifier_list')


# --------------------------------------------------------------------------- #
# Reviews
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager', 'staff')
def review_list(request):
    store = request.panel_store
    all_reviews = store.product_reviews.select_related('product', 'order__table')
    overall = all_reviews.aggregate(avg=Avg('rating'), count=Count('id'))
    visible_qs = all_reviews.filter(is_visible=True).order_by('-created_at')[:100]
    rating_map = product_ratings(store)
    rows = [
        (review, review.product, rating_map.get(review.product_id, {'avg': 0, 'count': 0}))
        for review in visible_qs
    ]
    return render(request, 'dashboard/reviews.html', {
        'reviews': rows,
        'rating_map': rating_map,
        'total_count': all_reviews.count(),
        'visible_count': all_reviews.filter(is_visible=True).count(),
        'overall_avg': round(float(overall['avg'] or 0), 1),
        'overall_count': overall['count'],
        'panel_section': 'reviews',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def review_set_visibility(request, review_id):
    store = request.panel_store
    review = get_object_or_404(ProductReview, pk=review_id, store=store)
    review.is_visible = not review.is_visible
    review.save(update_fields=['is_visible', 'updated_at'])
    log_action(
        action='catalog.review.toggled', request=request, store=store,
        object_type='ProductReview', object_id=review.pk,
        data={'product': str(review.product), 'visible': review.is_visible},
    )
    messages.success(request, 'وضعیت نمایش نظر به‌روزرسانی شد.')
    return redirect('catalog_review_list')





