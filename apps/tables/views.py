"""Table management + QR code rendering."""
import base64
import io

import qrcode
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.dashboard.decorators import role_required, store_panel_required
from apps.tenants.services import store_menu_url

from .models import Table


def _make_qr(url: str) -> qrcode.QRCode:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    return qr


def _qr_png_bytes(url: str) -> bytes:
    img = _make_qr(url).make_image(fill_color='black', back_color='white')
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    return buffer.getvalue()


def _qr_data_uri(url: str) -> str:
    return 'data:image/png;base64,' + base64.b64encode(_qr_png_bytes(url)).decode()


# --------------------------------------------------------------------------- #
# Dashboard
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager')
def table_list(request):
    store = request.panel_store
    if request.method == 'POST':
        form_name = request.POST.get('form')
        if form_name == 'create':
            name = (request.POST.get('name') or '').strip()
            capacity = request.POST.get('capacity') or 4
            if not name:
                messages.error(request, 'نام میز الزامی است.')
            elif store.tables.filter(name=name).exists():
                messages.error(request, 'میزی با این نام قبلاً تعریف شده است.')
            else:
                Table.objects.create(store=store, name=name, capacity=int(capacity))
                messages.success(request, f'میز «{name}» اضافه شد.')
                return redirect('table_list')

    table_entries = []
    for table in store.tables.all():
        menu_url = store_menu_url(store, table_token=table.qr_token)
        table_entries.append({
            'obj': table,
            'qr_url': menu_url,
            'qr_data_uri': _qr_data_uri(menu_url),
        })
    return render(
        request,
        'dashboard/tables.html',
        {
            'tables': table_entries,
            'panel_section': 'tables',
        },
    )


@store_panel_required
@role_required('owner', 'manager')
@require_POST
def table_delete(request, table_id):
    store = request.panel_store
    table = get_object_or_404(store.tables, pk=table_id)
    log_action(
        action='table.deleted', request=request, store=store,
        object_type='Table', object_id=table.pk, data={'name': table.name},
    )
    table.delete()
    messages.success(request, 'میز حذف شد.')
    return redirect('table_list')


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def table_set_status(request, table_id):
    """Occupy / free a table — staff-only action, audited (never via QR)."""
    store = request.panel_store
    table = get_object_or_404(store.tables, pk=table_id)
    new_status = request.POST.get('status')
    if new_status not in Table.Status.values:
        messages.error(request, 'وضعیت نامعتبر است.')
        return redirect('table_list')

    old = table.status
    table.status = new_status
    table.save(update_fields=['status', 'updated_at'])
    log_action(
        action='table.status_changed', request=request, store=store,
        object_type='Table', object_id=table.pk,
        data={'from': old, 'to': new_status, 'name': table.name},
    )
    messages.success(request, f'وضعیت میز «{table.name}» به «{table.get_status_display()}» تغییر کرد.')
    return redirect('table_list')


# --------------------------------------------------------------------------- #
# QR download / print
# --------------------------------------------------------------------------- #
@store_panel_required
def qr_download(request, table_id):
    store = request.panel_store
    table = get_object_or_404(store.tables, pk=table_id)
    url = store_menu_url(store, table_token=table.qr_token)
    return HttpResponse(
        _qr_png_bytes(url),
        content_type='image/png',
        headers={
            'Content-Disposition': f'attachment; filename="qr-{store.slug}-{table.pk}.png"',
        },
    )


@store_panel_required
def qr_print(request):
    store = request.panel_store
    entries = [
        {
            'name': t.name,
            'url': store_menu_url(store, table_token=t.qr_token),
            'data_uri': _qr_data_uri(store_menu_url(store, table_token=t.qr_token)),
        }
        for t in store.tables.exclude(status=Table.Status.DISABLED)
    ]
    return render(request, 'dashboard/qr_print.html', {'entries': entries, 'store': store})
