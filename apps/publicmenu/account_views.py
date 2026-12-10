"""Customer account inside the public menu — OTP session, no staff login.

A customer is only a *verified phone number* kept in the session, with one
entry per store:

* ``otp_challenge_customer`` — the pending OTP of the current menu sign-in.
* ``customers`` — ``{store.pk: {"phone", "name", "at"}}``, one entry per menu.

``django.contrib.auth`` is never called here, so a menu customer can never
reach ``/dashboard/``. Entries are stored per store on purpose: the same
phone number may be signed in to menu A and menu B independently, each with
its own display name and its own order history.

Order history has no FK back to the customer (an order is a snapshot, not an
account): ``Order.phone`` keeps the raw digits the customer typed and has no
index, so matching happens in Python after normalisation — the same cost as
a SQL filter over the store's ``(-created_at)`` index.
"""
from decimal import Decimal

from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.forms import OtpForm, PhoneForm
from apps.accounts.models import OTPChallenge, normalize_phone
from apps.accounts.services import (
    InvalidOTP,
    OTPError,
    request_otp,
    safe_next_url,
    verify_otp,
)
from apps.loyalty.models import CustomerProfile
from apps.loyalty.services import ACTIVE_ORDER_STATUSES, CLOSED_ORDER_STATUSES
from apps.orders.models import CustomerAddress, Order
from apps.tenants.models import Store
from apps.tenants.services import is_open_now
from apps.themes.services import get_or_create_store_theme

SESSION_OTP_KEY = 'otp_challenge_customer'
SESSION_CUSTOMERS_KEY = 'customers'
HISTORY_LIMIT = 50


def _page(store, **extra):
    """Shared context for the account pages: tenant + its live theme.

    The pages reuse the menu's visual language (``menu-lux.css``), so they
    need the same theme cover/logo/colours and the open/closed chip.
    """
    context = {
        'store': store,
        'theme': get_or_create_store_theme(store),
        'open_now': is_open_now(store),
    }
    context.update(extra)
    return context


def _tenant(request) -> Store:
    store = getattr(request, 'tenant', None)
    if store is None or store.status != Store.Status.ACTIVE:
        raise Http404('فروشگاهی با این آدرس پیدا نشد.')
    return store


def current_customer(request, store):
    """This store's signed-in customer entry, or ``None`` when signed out."""
    entry = (request.session.get(SESSION_CUSTOMERS_KEY) or {}).get(str(store.pk))
    if not isinstance(entry, dict) or not entry.get('phone'):
        return None
    return entry


def _menu_next(store, raw):
    """Only local paths of *this* menu survive (no open redirect)."""
    url = safe_next_url(raw)
    prefix = f'/m/{store.slug}/'
    if url and url.startswith(prefix):
        return url
    return None


def _display_name(store, phone, hint='', profile=None):
    """Best display name for ``phone`` inside ``store`` (read-only)."""
    if profile is None:
        profile = CustomerProfile.objects.filter(store=store, phone=phone).first()
    if profile is not None and profile.name:
        return profile.name
    return hint


ADDRESS_LABEL_LIMIT = 60
ADDRESS_TEXT_LIMIT = 500
ADDRESS_MAX_COUNT = 10


def saved_addresses(request, store):
    """This signed-in customer's saved addresses for *this* store, newest first.

    Empty list for guests — the checkout then falls back to the plain
    type-it-yourself address field, exactly as before.
    """
    entry = current_customer(request, store)
    if entry is None:
        return []
    try:
        phone = normalize_phone(entry['phone'])
    except Exception:
        return []
    return list(
        store.customer_addresses.filter(phone=phone)
        .order_by('-is_default', '-created_at')
    )


def _history(store, phone):
    """``(orders, name_hint)`` — this store's orders for the given phone.

    The cheap pass only reads ``(pk, phone, customer_name)`` and normalises
    each stored phone; full rows are then fetched for the matches alone.
    """
    ids = []
    name_hint = ''
    for pk, raw, customer_name in store.orders.order_by('-created_at').values_list(
        'pk', 'phone', 'customer_name'
    ):
        if normalize_phone(raw) != phone:
            continue
        if not name_hint and customer_name:
            name_hint = customer_name
        ids.append(pk)
        if len(ids) >= HISTORY_LIMIT:
            break
    if not ids:
        return store.orders.none(), name_hint
    orders = (
        store.orders.filter(pk__in=ids)
        .prefetch_related('items')
        .order_by('-created_at')
    )
    return orders, name_hint


def customer_login(request, slug=None):
    """Ask for the phone number and send an OTP for this menu only."""
    store = _tenant(request)
    if current_customer(request, store) is not None:
        return redirect('customer_account', slug=store.slug)

    error = None
    if request.method == 'POST':
        form = PhoneForm(request.POST)
        if form.is_valid():
            try:
                challenge, dev_code = request_otp(
                    form.cleaned_data['phone'],
                    OTPChallenge.Purpose.CUSTOMER,
                    request.META.get('REMOTE_ADDR'),
                )
            except OTPError as exc:
                error = str(exc)
            else:
                request.session[SESSION_OTP_KEY] = {
                    'id': challenge.pk,
                    'phone': challenge.phone,
                    'purpose': challenge.purpose,
                    'store': store.pk,
                    'next': _menu_next(store, request.POST.get('next')),
                    'dev_code': dev_code,
                }
                return redirect('customer_verify', slug=store.slug)
    else:
        form = PhoneForm()

    return render(request, 'publicmenu/login.html', _page(
        store,
        form=form,
        error=error,
        next=_menu_next(store, request.POST.get('next') or request.GET.get('next')) or '',
    ))


def customer_verify(request, slug=None):
    """Consume the OTP and sign the customer into this menu's session."""
    store = _tenant(request)
    session_data = request.session.get(SESSION_OTP_KEY)
    if not isinstance(session_data, dict) or session_data.get('store') != store.pk:
        return redirect('customer_login', slug=store.slug)
    if current_customer(request, store) is not None:
        return redirect('customer_account', slug=store.slug)

    purpose = session_data.get('purpose')
    error = None
    if request.method == 'POST':
        if purpose != OTPChallenge.Purpose.CUSTOMER:
            return redirect('customer_login', slug=store.slug)
        form = OtpForm(request.POST)
        if form.is_valid():
            try:
                verify_otp(
                    session_data['phone'],
                    form.cleaned_data['code'],
                    purpose,
                    ip=request.META.get('REMOTE_ADDR'),
                )
            except InvalidOTP as exc:
                error = str(exc)
            except OTPError as exc:
                error = str(exc)
            else:
                phone = normalize_phone(session_data['phone'])
                name = _display_name(store, phone)
                # The OTP challenge lived in this session id — rotate it
                # before it becomes an authenticated-looking session.
                request.session.cycle_key()
                request.session.pop(SESSION_OTP_KEY, None)
                customers = request.session.get(SESSION_CUSTOMERS_KEY) or {}
                customers[str(store.pk)] = {
                    'phone': phone,
                    'name': name,
                    'at': timezone.now().isoformat(),
                }
                request.session[SESSION_CUSTOMERS_KEY] = customers
                next_url = _menu_next(
                    store, request.POST.get('next') or session_data.get('next')
                )
                return redirect(next_url or reverse('menu_page', kwargs={'slug': store.slug}))
    else:
        form = OtpForm()

    return render(request, 'publicmenu/verify.html', _page(
        store,
        form=form,
        error=error,
        phone=session_data['phone'],
        dev_code=session_data.get('dev_code') or '',
        next=_menu_next(store, session_data.get('next')) or '',
    ))


@require_POST
def customer_logout(request, slug=None):
    """Sign out of this menu only — other stores' entries stay intact."""
    store = _tenant(request)
    customers = request.session.get(SESSION_CUSTOMERS_KEY) or {}
    if str(store.pk) in customers:
        del customers[str(store.pk)]
        request.session[SESSION_CUSTOMERS_KEY] = customers

    session_data = request.session.get(SESSION_OTP_KEY)
    if isinstance(session_data, dict) and session_data.get('store') == store.pk:
        request.session.pop(SESSION_OTP_KEY, None)
    return redirect('menu_page', slug=store.slug)


def customer_account(request, slug=None):
    """Order history + read-only loyalty profile for the signed-in customer."""
    store = _tenant(request)
    entry = current_customer(request, store)
    if entry is None:
        return redirect('customer_login', slug=store.slug)

    phone = normalize_phone(entry['phone'])
    orders, name_hint = _history(store, phone)
    profile = CustomerProfile.objects.filter(store=store, phone=phone).first()
    name = _display_name(
        store, phone, hint=entry.get('name') or name_hint, profile=profile,
    )

    # Keep the session copy in step with the profile (names are edited from
    # the panel), so the checkout prefill always shows the best name.
    if name and name != entry.get('name'):
        entry['name'] = name
        customers = request.session.get(SESSION_CUSTOMERS_KEY) or {}
        customers[str(store.pk)] = entry
        request.session[SESSION_CUSTOMERS_KEY] = customers

    # Stats follow the loyalty rule (see apps/loyalty/services.py): a count
    # only once it is paid or in the kitchen, never when rejected/cancelled/
    # refunded. The history list below still shows every order as-is.
    qualifying = [
        o for o in orders
        if o.status not in CLOSED_ORDER_STATUSES
        and (o.payment_status == Order.PaymentStatus.PAID or o.status in ACTIVE_ORDER_STATUSES)
    ]

    return render(request, 'publicmenu/account.html', _page(
        store,
        phone=phone,
        name=name,
        since=entry.get('at') or '',
        orders=orders,
        profile=profile,
        addresses=list(
            store.customer_addresses.filter(phone=phone)
            .order_by('-is_default', '-created_at')
        ),
        stats_orders_count=len(qualifying),
        stats_total_spent=sum((o.total_amount or Decimal('0') for o in qualifying), Decimal('0')),
    ))


@require_POST
def customer_update_name(request, slug=None):
    """Let the signed-in menu customer retune the display name of this store."""
    store = _tenant(request)
    entry = current_customer(request, store)
    if entry is None:
        return redirect('customer_login', slug=store.slug)

    name = (request.POST.get('name') or '').strip()[:120]
    phone = normalize_phone(entry['phone'])
    profile = CustomerProfile.objects.filter(store=store, phone=phone).first()
    if profile is not None:
        profile.name = name
        profile.save(update_fields=['name'])

    customers = request.session.get(SESSION_CUSTOMERS_KEY) or {}
    if str(store.pk) in customers:
        customers[str(store.pk)]['name'] = name
        request.session[SESSION_CUSTOMERS_KEY] = customers

    return redirect('customer_account', slug=store.slug)


def _owned_address(request, store, pk):
    """The signed-in customer's own address row, or ``None`` (ownership)."""
    entry = current_customer(request, store)
    if entry is None:
        return None, None
    try:
        phone = normalize_phone(entry['phone'])
    except Exception:
        return None, None
    address = store.customer_addresses.filter(pk=pk, phone=phone).first()
    return address, phone


@require_POST
def customer_address_add(request, slug=None):
    """Save a new delivery address for the signed-in customer of this store."""
    store = _tenant(request)
    entry = current_customer(request, store)
    if entry is None:
        return redirect('customer_login', slug=store.slug)
    phone = normalize_phone(entry['phone'])

    label = (request.POST.get('label') or '').strip()[:ADDRESS_LABEL_LIMIT]
    text = (request.POST.get('address') or '').strip()[:ADDRESS_TEXT_LIMIT]
    if text:
        # Keep the per-customer cap cheap; the first saved address becomes
        # the default so the checkout pre-selects something useful.
        first = not store.customer_addresses.filter(phone=phone).exists()
        if not first and store.customer_addresses.filter(
            phone=phone,
        ).count() >= ADDRESS_MAX_COUNT:
            return redirect('customer_account', slug=store.slug)
        CustomerAddress.objects.create(
            store=store,
            phone=phone,
            label=label or 'آدرس',
            address=text,
            is_default=first,
        )
    return redirect('customer_account', slug=store.slug)


@require_POST
def customer_address_edit(request, slug=None, pk=None):
    """Update one of the signed-in customer's own addresses (from the modal)."""
    store = _tenant(request)
    address, _phone = _owned_address(request, store, pk)
    if address is None:
        return redirect('customer_account', slug=store.slug)
    label = (request.POST.get('label') or '').strip()[:ADDRESS_LABEL_LIMIT]
    text = (request.POST.get('address') or '').strip()[:ADDRESS_TEXT_LIMIT]
    if text:
        address.label = label or 'آدرس'
        address.address = text
        address.save(update_fields=['label', 'address'])
    return redirect('customer_account', slug=store.slug)


@require_POST
def customer_address_delete(request, slug=None, pk=None):
    """Delete one of *this* customer's addresses (never someone else's)."""
    store = _tenant(request)
    address, _phone = _owned_address(request, store, pk)
    if address is not None:
        was_default = address.is_default
        address.delete()
        # Keep a default around when the default one was removed.
        if was_default:
            next_up = store.customer_addresses.filter(phone=_phone).first()
            if next_up is not None and not store.customer_addresses.filter(
                phone=_phone, is_default=True,
            ).exists():
                next_up.is_default = True
                next_up.save(update_fields=['is_default'])
    return redirect('customer_account', slug=store.slug)


@require_POST
def customer_address_default(request, slug=None, pk=None):
    """Make one address the default within this customer's own list."""
    store = _tenant(request)
    address, phone = _owned_address(request, store, pk)
    if address is not None and phone:
        store.customer_addresses.filter(phone=phone).update(is_default=False)
        address.is_default = True
        address.save(update_fields=['is_default'])
    return redirect('customer_account', slug=store.slug)
