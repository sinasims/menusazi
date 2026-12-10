"""Store-panel views for delivery zones, couriers and the manual delivery board."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from apps.dashboard.pagination import PER_PAGE_CHOICES, paginate_queryset

from apps.audit.services import log_action
from apps.dashboard.decorators import role_required, store_panel_required
from apps.orders.models import Order
from apps.tenants.models import Store

from .forms import CourierForm, DeliveryAssignForm, DeliveryStatusForm, DeliveryZoneForm
from .models import Courier, Delivery, DeliveryZone
from .services import (
    ALLOWED_TRANSITIONS,
    COURIER_VISIBLE_STATUSES,
    FULFILLMENT_ORDER_STATUSES,
    DeliveryError,
    assign_courier,
    courier_can_see,
    set_delivery_status,
)


# --------------------------------------------------------------------------- #
# Delivery zones
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager', 'staff')
def delivery_zone_list(request):
    store = request.panel_store
    return render(
        request,
        'dashboard/delivery_zones.html',
        {'zones': store.delivery_zones.all(), 'panel_section': 'delivery'},
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
def delivery_zone_create(request):
    store = request.panel_store
    if request.method == 'POST':
        form = DeliveryZoneForm(request.POST, store=store)
        if form.is_valid():
            zone = form.save(commit=False)
            zone.store = store
            zone.save()
            log_action(
                action='delivery.zone.created', request=request, store=store,
                object_type='DeliveryZone', object_id=zone.pk, data={'name': zone.name},
            )
            messages.success(request, f'منطقه «{zone.name}» اضافه شد.')
            return redirect('delivery_zone_list')
    else:
        form = DeliveryZoneForm(store=store)
    return render(
        request,
        'dashboard/delivery_zone_form.html',
        {'form': form, 'panel_section': 'delivery'},
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
def delivery_zone_edit(request, zone_id):
    store = request.panel_store
    zone = get_object_or_404(store.delivery_zones, pk=zone_id)
    if request.method == 'POST':
        form = DeliveryZoneForm(request.POST, instance=zone, store=store)
        if form.is_valid():
            form.save()
            log_action(
                action='delivery.zone.updated', request=request, store=store,
                object_type='DeliveryZone', object_id=zone.pk, data={'name': zone.name},
            )
            messages.success(request, 'منطقه ارسال ویرایش شد.')
            return redirect('delivery_zone_list')
    else:
        form = DeliveryZoneForm(instance=zone, store=store)
    return render(
        request,
        'dashboard/delivery_zone_form.html',
        {'form': form, 'zone': zone, 'panel_section': 'delivery'},
    )


# --------------------------------------------------------------------------- #
# Couriers
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager', 'staff')
def courier_list(request):
    store = request.panel_store
    return render(
        request,
        'dashboard/delivery_couriers.html',
        {'couriers': store.couriers.all(), 'panel_section': 'delivery'},
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
def courier_create(request):
    store = request.panel_store
    if request.method == 'POST':
        form = CourierForm(request.POST, store=store)
        if form.is_valid():
            courier = form.save(commit=False)
            courier.store = store
            courier.save()
            log_action(
                action='delivery.courier.created', request=request, store=store,
                object_type='Courier', object_id=courier.pk, data={'name': courier.name},
            )
            messages.success(request, f'پیک «{courier.name}» اضافه شد.')
            return redirect('courier_list')
    else:
        form = CourierForm(store=store)
    return render(
        request,
        'dashboard/delivery_courier_form.html',
        {'form': form, 'panel_section': 'delivery'},
    )


@store_panel_required
@role_required('owner', 'manager', 'staff')
def courier_edit(request, courier_id):
    store = request.panel_store
    courier = get_object_or_404(store.couriers, pk=courier_id)
    if request.method == 'POST':
        form = CourierForm(request.POST, instance=courier, store=store)
        if form.is_valid():
            form.save()
            log_action(
                action='delivery.courier.updated', request=request, store=store,
                object_type='Courier', object_id=courier.pk, data={'name': courier.name},
            )
            messages.success(request, 'پیک ویرایش شد.')
            return redirect('courier_list')
    else:
        form = CourierForm(instance=courier, store=store)
    return render(
        request,
        'dashboard/delivery_courier_form.html',
        {'form': form, 'courier': courier, 'panel_section': 'delivery'},
    )


# --------------------------------------------------------------------------- #
# Delivery board
# --------------------------------------------------------------------------- #
def _board_entries(store, status_filter=''):
    orders = store.orders.filter(
        order_type=Order.OrderType.DELIVERY,
    ).select_related(
        'delivery_assignment', 'delivery_assignment__courier',
    ).order_by('-created_at')
    if status_filter in Delivery.Status.values:
        orders = orders.filter(delivery_assignment__status=status_filter)

    entries = []
    for order in orders:
        delivery = getattr(order, 'delivery_assignment', None)
        can_dispatch = order.status in FULFILLMENT_ORDER_STATUSES
        can_assign = can_dispatch and (
            delivery is None
            or delivery.status in {
                Delivery.Status.PENDING_ASSIGNMENT, Delivery.Status.FAILED,
            }
        )
        entries.append({
            'order': order,
            'delivery': delivery,
            'can_dispatch': can_dispatch,
            'can_assign': can_assign,
            'assign_form': (
                DeliveryAssignForm(store=store, prefix=f'assign-{order.pk}')
                if can_assign else None
            ),
            'status_form': (
                DeliveryStatusForm(
                    current_status=delivery.status, prefix=f'status-{order.pk}',
                ) if delivery and can_dispatch else None
            ),
        })
    return entries


@store_panel_required
@role_required('owner', 'manager', 'staff')
def delivery_board(request):
    """List delivery orders and handle manual assignment / status changes."""
    store = request.panel_store

    if request.method == 'POST':
        action = request.POST.get('form')
        order = get_object_or_404(
            store.orders, pk=request.POST.get('order_id'),
            order_type=Order.OrderType.DELIVERY,
        )
        if action == 'assign':
            form = DeliveryAssignForm(request.POST, store=store, prefix=f'assign-{order.pk}')
            if form.is_valid():
                try:
                    delivery = assign_courier(
                        order, form.cleaned_data['courier'], request=request,
                    )
                except DeliveryError as exc:
                    messages.error(request, str(exc))
                else:
                    note = (form.cleaned_data.get('note') or '').strip()
                    if note:
                        delivery.note = note
                        delivery.save(update_fields=['note', 'updated_at'])
                    messages.success(request, f'پیک سفارش «{order.display_number}» تعیین شد.')
                    return redirect('delivery_board')
            else:
                messages.error(request, 'پیک انتخابشده معتبر نیست.')
        elif action == 'status':
            delivery = get_object_or_404(Delivery, order=order, store=store)
            form = DeliveryStatusForm(
                request.POST, current_status=delivery.status, prefix=f'status-{order.pk}',
            )
            if form.is_valid():
                try:
                    set_delivery_status(
                        order, form.cleaned_data['status'], request=request,
                    )
                except DeliveryError as exc:
                    messages.error(request, str(exc))
                else:
                    note = (form.cleaned_data.get('note') or '').strip()
                    if note:
                        delivery.note = note
                        delivery.save(update_fields=['note', 'updated_at'])
                    messages.success(request, 'وضعیت ارسال بهروزرسانی شد.')
                    return redirect('delivery_board')
            else:
                messages.error(request, 'وضعیت انتخابشده مجاز نیست.')
        else:
            messages.error(request, 'درخواست نامعتبر است.')
        return redirect('delivery_board')

    status_filter = request.GET.get('status', '')
    entries = _board_entries(store, status_filter)
    page_obj, page_links, per_page = paginate_queryset(entries, request, 12)
    return render(
        request,
        'dashboard/delivery_board.html',
        {
            'entries': page_obj,
            'page_obj': page_obj,
            'page_links': page_links,
            'per_page': per_page,
            'per_page_choices': PER_PAGE_CHOICES,
            'status_choices': Delivery.Status.choices,
            'status_filter': status_filter,
            'panel_section': 'delivery',
        },
    )


# --------------------------------------------------------------------------- #
# Courier app — a courier sees ONLY orders assigned to them (PRD 13)
# --------------------------------------------------------------------------- #
COURIER_STATUSES = {
    Delivery.Status.PICKED_UP,
    Delivery.Status.IN_TRANSIT,
    Delivery.Status.DELIVERED,
    Delivery.Status.FAILED,
}


@login_required
def courier_orders(request):
    """Minimal courier view; no store membership or manager privileges needed."""
    profiles = request.user.courier_profiles.filter(
        is_active=True, store__status=Store.Status.ACTIVE,
    ).select_related('store')
    stores = [profile.store for profile in profiles]
    store = next(
        (item for item in stores if item.slug == request.GET.get('store')),
        stores[0] if stores else None,
    )

    if request.method == 'POST' and store is not None:
        delivery = get_object_or_404(
            Delivery, pk=request.POST.get('delivery_id'), store=store,
            courier__user=request.user,
        )
        if not courier_can_see(request.user, delivery.order):
            raise PermissionDenied('این سفارش به شما واگذار نشده است.')
        new_status = request.POST.get('status')
        if new_status not in COURIER_STATUSES:
            messages.error(request, 'وضعیت انتخابشده مجاز نیست.')
        else:
            try:
                set_delivery_status(delivery.order, new_status, request=request)
            except DeliveryError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, 'وضعیت سفارش بهروزرسانی شد.')
        return redirect(f'/courier/?store={store.slug}')

    deliveries = []
    if store is not None:
        candidates = (
            Delivery.objects.filter(
                store=store, courier__user=request.user,
                status__in=COURIER_VISIBLE_STATUSES,
            )
            .select_related('order', 'order__table', 'courier', 'zone')
            .order_by('-assigned_at', '-pk')
        )
        for delivery in candidates:
            # Defence in depth: the shared service is the single source of truth.
            if courier_can_see(request.user, delivery.order):
                next_options = sorted(
                    ALLOWED_TRANSITIONS.get(delivery.status, set()) & COURIER_STATUSES,
                    key=lambda item: list(Delivery.Status.values).index(item),
                )
                deliveries.append((delivery, [
                    (value, Delivery.Status(value).label) for value in next_options
                ]))

    return render(request, 'courier/orders.html', {
        'stores': stores,
        'store': store,
        'deliveries': deliveries,
    })
