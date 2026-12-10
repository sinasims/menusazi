"""Store-panel views for orders, reservations and ordering settings."""
from urllib.parse import quote

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from apps.dashboard.pagination import paginate_queryset, PER_PAGE_CHOICES
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.dashboard.decorators import role_required, store_panel_required
from apps.dashboard.permissions import can, can_set_order_status
from apps.delivery.forms import DeliveryAssignForm
from apps.delivery.models import Delivery
from apps.delivery.services import (
    FULFILLMENT_ORDER_STATUSES, DeliveryError, assign_courier,
)

from .forms import OrderPaymentStatusForm, OrderSettingsForm, OrderStatusForm
from .models import Order, Reservation, StoreOrderSettings
from .services import (
    ALLOWED_TRANSITIONS, PAYMENT_STATUS_TRANSITIONS, RESERVATION_STATUS_TRANSITIONS,
    OrderError, get_settings, set_order_payment_status, set_order_status,
    set_reservation_status,
)


def _status_choices(current, role=None):
    """Offer the current value plus server-approved next states for this role."""
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    return [
        (value, label) for value, label in Order.Status.choices
        if value == current
        or (value in allowed and (
            role is None or can_set_order_status(role, value)
        ))
    ]


def _reservation_status_choices(current):
    """Offer the current reservation state plus its allowed next states."""
    allowed = RESERVATION_STATUS_TRANSITIONS.get(current, set())
    return [
        (value, label) for value, label in Reservation.Status.choices
        if value == current or value in allowed
    ]


def _payment_choices(current):
    allowed = PAYMENT_STATUS_TRANSITIONS.get(current, set())
    return [
        (value, label) for value, label in Order.PaymentStatus.choices
        if value == current or value in allowed
    ]


def _can_manage_payment(request):
    return can(request.panel_membership.role, 'payments.manage')


def _back_to_list(status_filter='', page=''):
    url = reverse('order_list')
    params = []
    if status_filter:
        params.append('status=' + quote(status_filter))
    try:
        page_number = int(page)
    except (TypeError, ValueError):
        page_number = 0
    if page_number > 1:
        params.append('page=' + str(page_number))
    return redirect(url + ('?' + '&'.join(params) if params else ''))


# pagination moved to apps.dashboard.pagination


@store_panel_required
@role_required('owner', 'manager', 'staff')
def orders_list(request):
    store = request.panel_store
    status = request.GET.get('status', '')

    if request.method == 'POST':
        try:
            order_id = int(request.POST.get('order_id') or '')
        except (TypeError, ValueError):
            messages.error(request, 'سفارش نامعتبر است.')
            return _back_to_list(status)
        order = get_object_or_404(Order, pk=order_id, store=store)
        back = request.POST.get('back') or ''
        page = request.POST.get('page') or ''
        which = request.POST.get('form')

        if which == 'status':
            target = request.POST.get(f'status-{order_id}-status') or ''
            if not can_set_order_status(request.panel_membership.role, target):
                messages.error(request, 'دسترسی ندارید؛ مجوز تغییر این وضعیت سفارش را ندارید.')
                return _back_to_list(back, page)
            form = OrderStatusForm(
                request.POST, prefix=f'status-{order_id}',
                choices=_status_choices(
                    order.status, request.panel_membership.role,
                ),
            )
            if form.is_valid():
                try:
                    set_order_status(order, form.cleaned_data['status'],
                                     note=(request.POST.get('note') or '').strip())
                    messages.success(request, 'وضعیت سفارش بهروزرسانی شد.')
                except OrderError as exc:
                    messages.error(request, str(exc))
            else:
                messages.error(request, 'وضعیت نامعتبر است.')
        elif which == 'payment':
            if not _can_manage_payment(request):
                messages.error(request, 'مجوز تغییر وضعیت پرداخت را ندارید.')
            else:
                form = OrderPaymentStatusForm(
                    request.POST, prefix=f'payment-{order_id}',
                    choices=_payment_choices(order.payment_status),
                )
                if form.is_valid():
                    try:
                        set_order_payment_status(
                            order, form.cleaned_data['payment_status'],
                            note=(request.POST.get('note') or '').strip(),
                        )
                        messages.success(request, 'وضعیت پرداخت بهروزرسانی شد.')
                    except OrderError as exc:
                        messages.error(request, str(exc))
                else:
                    messages.error(request, 'وضعیت پرداخت نامعتبر است.')
        elif which == 'assign':
            if not can(request.panel_membership.role, 'delivery.manage'):
                messages.error(request, 'دسترسی ندارید؛ مجوز تعیین پیک را ندارید.')
            elif order.order_type != Order.OrderType.DELIVERY:
                messages.error(request, 'این سفارش قابل واگذاری به پیک نیست.')
            else:
                form = DeliveryAssignForm(
                    request.POST, store=store, prefix=f'assign-{order_id}',
                )
                if form.is_valid():
                    try:
                        assign_courier(
                            order, form.cleaned_data['courier'], request=request,
                        )
                    except DeliveryError as exc:
                        messages.error(request, str(exc))
                    else:
                        messages.success(
                            request, f'پیک سفارش «{order.display_number}» تعیین شد.',
                        )
                else:
                    messages.error(request, 'پیک انتخابشده معتبر نیست.')
        else:
            messages.error(request, 'درخواست نامعتبر است.')
        return _back_to_list(back, page)

    orders = store.orders.select_related(
        'table', 'payment', 'delivery_assignment', 'delivery_assignment__courier',
    ).prefetch_related('items')
    if status in Order.Status.values:
        orders = orders.filter(status=status)
    page_obj, page_links, per_page = paginate_queryset(orders, request, 20)
    can_manage_delivery = can(request.panel_membership.role, 'delivery.manage')
    rows = []
    for order in page_obj:
        delivery = getattr(order, 'delivery_assignment', None)
        assignable = (
            can_manage_delivery
            and order.status in FULFILLMENT_ORDER_STATUSES
            and order.order_type == Order.OrderType.DELIVERY
            and delivery is not None
            and delivery.status in {
                Delivery.Status.PENDING_ASSIGNMENT, Delivery.Status.FAILED,
            }
        )
        rows.append({
            'order': order,
            'delivery': delivery,
            'assign_form': (
                DeliveryAssignForm(store=store, prefix=f'assign-{order.pk}')
                if assignable else None
            ),
            'status_form': OrderStatusForm(
                prefix=f'status-{order.pk}', choices=_status_choices(
                    order.status, request.panel_membership.role,
                ),
            ),
            'payment_form': OrderPaymentStatusForm(
                prefix=f'payment-{order.pk}', choices=_payment_choices(order.payment_status),
            ),
        })
    return render(request, 'dashboard/orders.html', {
        'rows': rows,
        'page_obj': page_obj,
        'page_links': page_links,
        'per_page': per_page,
        'per_page_choices': PER_PAGE_CHOICES,
        'status_filter': status,
        'status_choices': Order.Status.choices,
        'can_manage_payment': _can_manage_payment(request),
        'can_manage_status': (
            can(request.panel_membership.role, 'orders.status')
            or can(request.panel_membership.role, 'orders.kitchen_status')
        ),
        'can_manage_delivery': can_manage_delivery,
        'panel_section': 'orders',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def order_detail(request, order_id):
    store = request.panel_store
    order = get_object_or_404(
        Order.objects.select_related(
            'table', 'payment', 'store',
            'delivery_assignment', 'delivery_assignment__courier',
        ).prefetch_related('items'),
        pk=order_id, store=store,
    )
    return render(request, 'dashboard/order_detail.html', {
        'order': order,
        'items': order.items.all(),
        'delivery': getattr(order, 'delivery_assignment', None),
        'status_choices': _status_choices(
            order.status, request.panel_membership.role,
        ),
        'payment_form': OrderPaymentStatusForm(choices=_payment_choices(order.payment_status)),
        'can_manage_payment': _can_manage_payment(request),
        'can_manage_status': (
            can(request.panel_membership.role, 'orders.status')
            or can(request.panel_membership.role, 'orders.kitchen_status')
        ),
        'panel_section': 'orders',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def kitchen_board(request):
    """PRD 16.3 — live kitchen display for active orders only."""
    store = request.panel_store
    active = [
        Order.Status.AWAITING_ACCEPTANCE,
        Order.Status.ACCEPTED,
        Order.Status.PREPARING,
        Order.Status.READY,
    ]
    orders = (
        store.orders.filter(status__in=active)
        .select_related('table').prefetch_related('items')
        .order_by('-created_at')
    )
    page_obj, page_links, per_page = paginate_queryset(orders, request, 12)
    role = request.panel_membership.role
    transitions = {
        order.pk: [
            (value, label) for value, label in Order.Status.choices
            if value in ALLOWED_TRANSITIONS.get(order.status, set())
            and can_set_order_status(role, value)
        ]
        for order in page_obj
    }
    now = timezone.now()
    elapsed = {
        order.pk: max(0, int((now - order.created_at).total_seconds() // 60))
        for order in page_obj
    }
    return render(request, 'dashboard/kitchen.html', {
        'orders': page_obj,
        'page_obj': page_obj,
        'page_links': page_links,
        'per_page': per_page,
        'per_page_choices': PER_PAGE_CHOICES,
        'transitions': transitions,
        'elapsed': elapsed,
        'now': now,
        'panel_section': 'kitchen',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def order_receipt(request, order_id):
    """PRD 16.1 — 58/80 mm browser-printable receipt."""
    store = request.panel_store
    order = get_object_or_404(Order, pk=order_id, store=store)
    paper = request.GET.get('paper')
    return render(request, 'dashboard/receipt.html', {
        'order': order,
        'items': order.items.all(),
        'paper': paper if paper in ('58', '80') else '80',
        'autoprint': request.GET.get('autoprint') == '1',
        'store': store,
        'panel_section': 'orders',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff', 'kitchen')
@require_POST
def order_set_status(request, order_id):
    store = request.panel_store
    order = get_object_or_404(Order, pk=order_id, store=store)
    target = request.POST.get('status', '')
    if not can_set_order_status(request.panel_membership.role, target):
        raise PermissionDenied('دسترسی ندارید؛ مجوز تغییر این وضعیت سفارش را ندارید.')
    try:
        set_order_status(order, target,
                         note=(request.POST.get('note') or '').strip())
        messages.success(request, 'وضعیت سفارش بهروزرسانی شد.')
    except OrderError as exc:
        messages.error(request, str(exc))
    back = request.POST.get('back') or ''
    if url_has_allowed_host_and_scheme(
        back, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return redirect(back)
    return redirect('order_detail', order_id=order.pk)


@store_panel_required
@role_required('owner', 'manager')
@require_POST
def order_set_payment(request, order_id):
    store = request.panel_store
    order = get_object_or_404(Order, pk=order_id, store=store)
    form = OrderPaymentStatusForm(
        request.POST, choices=_payment_choices(order.payment_status),
    )
    if form.is_valid():
        try:
            set_order_payment_status(
                order, form.cleaned_data['payment_status'],
                note=(request.POST.get('note') or '').strip(),
            )
            messages.success(request, 'وضعیت پرداخت بهروزرسانی شد.')
        except OrderError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, 'وضعیت پرداخت نامعتبر است.')
    return redirect('order_detail', order_id=order.pk)


@store_panel_required
@role_required('owner', 'manager', 'staff')
def reservations_list(request):
    store = request.panel_store
    status = request.GET.get('status', '')
    reservations = store.reservations.select_related('table')
    if status in Reservation.Status.values:
        reservations = reservations.filter(status=status)
    reservations = reservations.order_by('-reserve_date', '-reserve_time', '-pk')
    page_obj, page_links, per_page = paginate_queryset(reservations, request, 20)
    for item in page_obj:
        item.status_choices = _reservation_status_choices(item.status)
    return render(request, 'dashboard/reservations.html', {
        'reservations': page_obj,
        'page_obj': page_obj,
        'page_links': page_links,
        'per_page': per_page,
        'per_page_choices': PER_PAGE_CHOICES,
        'status_filter': status,
        'status_choices': Reservation.Status.choices,
        'panel_section': 'reservations',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def reservation_set_status(request, reservation_id):
    store = request.panel_store
    reservation = get_object_or_404(Reservation, pk=reservation_id, store=store)
    try:
        updated = set_reservation_status(
            store, reservation, request.POST.get('status'), request=request,
        )
    except OrderError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f'رزرو «{updated.customer_name}» {updated.get_status_display()} شد.',
        )
    return redirect('reservation_list')


@store_panel_required
@role_required('owner', 'manager')
def order_settings(request):
    store = request.panel_store
    cfg = get_settings(store)
    if request.method == 'POST':
        form = OrderSettingsForm(request.POST, instance=cfg)
        if form.is_valid():
            form.save()
            messages.success(request, 'تنظیمات سفارش و پرداخت ذخیره شد.')
            return redirect('order_settings')
    else:
        form = OrderSettingsForm(instance=cfg)
    return render(request, 'dashboard/order_settings.html', {
        'form': form,
        'panel_section': 'order_settings',
    })
