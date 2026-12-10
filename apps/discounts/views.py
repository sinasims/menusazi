"""Store-panel coupon management views."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.dashboard.decorators import role_required, store_panel_required

from .forms import CouponForm
from .models import CouponUse

PANEL_SECTION = 'discounts'


@store_panel_required
@role_required('owner', 'manager', 'staff')
def coupon_list(request):
    store = request.panel_store
    coupons = store.coupons.all()
    query = (request.GET.get('q') or '').strip()
    if query:
        coupons = coupons.filter(code__icontains=query)

    return render(request, 'dashboard/coupons.html', {
        'coupons': coupons,
        'query': query,
        'uses_total': CouponUse.objects.filter(coupon__store=store).count(),
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def coupon_create(request):
    store = request.panel_store
    if request.method == 'POST':
        form = CouponForm(request.POST, store=store)
        if form.is_valid():
            coupon = form.save(commit=False)
            coupon.store = store
            coupon.save()
            log_action(
                action='discounts.coupon.created', request=request, store=store,
                object_type='Coupon', object_id=coupon.pk, data={'code': coupon.code},
            )
            messages.success(request, 'کوپن اضافه شد.')
            return redirect('coupon_list')
    else:
        form = CouponForm(store=store)

    return render(request, 'dashboard/coupon_form.html', {
        'form': form,
        'coupon': None,
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def coupon_edit(request, coupon_id):
    store = request.panel_store
    coupon = get_object_or_404(store.coupons, pk=coupon_id)
    if request.method == 'POST':
        form = CouponForm(request.POST, instance=coupon, store=store)
        if form.is_valid():
            form.save()
            log_action(
                action='discounts.coupon.updated', request=request, store=store,
                object_type='Coupon', object_id=coupon.pk, data={'code': coupon.code},
            )
            messages.success(request, 'کوپن ویرایش شد.')
            return redirect('coupon_list')
    else:
        form = CouponForm(instance=coupon, store=store)

    return render(request, 'dashboard/coupon_form.html', {
        'form': form,
        'coupon': coupon,
        'panel_section': PANEL_SECTION,
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def coupon_toggle(request, coupon_id):
    store = request.panel_store
    coupon = get_object_or_404(store.coupons, pk=coupon_id)
    coupon.is_active = not coupon.is_active
    coupon.save(update_fields=['is_active', 'updated_at'])
    log_action(
        action='discounts.coupon.toggled', request=request, store=store,
        object_type='Coupon', object_id=coupon.pk, data={'is_active': coupon.is_active},
    )
    messages.success(
        request,
        f'کوپن «{coupon.code}» {"فعال" if coupon.is_active else "غیرفعال"} شد.',
    )
    return redirect('coupon_list')


@store_panel_required
@role_required('owner', 'manager', 'staff')
def coupon_usages(request):
    store = request.panel_store
    uses = CouponUse.objects.filter(coupon__store=store).select_related('coupon', 'order')
    query = (request.GET.get('q') or '').strip()
    if query:
        uses = uses.filter(coupon__code__icontains=query) | uses.filter(phone__icontains=query)
    return render(request, 'dashboard/coupon_usages.html', {
        'uses': uses,
        'query': query,
        'panel_section': PANEL_SECTION,
    })
