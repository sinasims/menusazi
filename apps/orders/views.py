"""Public ordering, payment callback and reservation endpoints."""
import json
import logging
from decimal import Decimal

from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_time
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.models import normalize_phone
from apps.catalog.models import Product
from apps.catalog.reviews import (
    REVIEWABLE_STATUSES,
    ReviewError,
    product_ratings,
    reviews_for_order,
    submit_review,
)
from apps.core.text import clean_plain_text
from apps.core.jalali import parse_jalali_date
from apps.core.ratelimit import RateLimitExceeded, client_ip, consume
from apps.discounts.services import CouponError, preview_coupon
from apps.tenants.models import Store

from .models import Order, StoreOrderSettings
from .services import (
    OrderError,
    create_order,
    create_reservation,
    quote_cart,
    start_online_payment,
    verify_online_payment,
)

logger = logging.getLogger('apps.orders.views')


def _tenant(request) -> Store:
    store = getattr(request, 'tenant', None)
    if store is None or store.status != Store.Status.ACTIVE:
        raise Http404('فروشگاهی با این آدرس پیدا نشد.')
    return store


def _json(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise OrderError('دادههای ارسالشده نامعتبر است.')
    if not isinstance(data, dict):
        raise OrderError('دادههای ارسالشده نامعتبر است.')
    return data


def _status_url(store, order):
    return reverse('orders_public_status', kwargs={'slug': store.slug, 'token': order.token})


def _rate_limited(request, scopes, phone=''):
    """Return a 429 response when any of the scopes is exhausted."""
    try:
        for scope in scopes:
            consume(scope, client_ip(request))
        if phone:
            try:
                phone = normalize_phone(phone)
            except Exception:
                phone = ''
            if phone:
                for scope in scopes:
                    phone_scope = {
                        'order_create': 'order_phone',
                        'reservation_create': 'reservation_phone',
                    }.get(scope)
                    if phone_scope:
                        consume(phone_scope, phone)
    except RateLimitExceeded as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=429)
    return None


@require_POST
def order_create(request, slug=None):
    store = _tenant(request)
    try:
        data = _json(request)
        limited = _rate_limited(request, ['order_create'], data.get('phone', ''))
        if limited:
            return limited

        table_token = (data.get('table_token') or '').strip()
        table = store.tables.filter(qr_token=table_token).first() if table_token else None
        if table_token and table is None:
            raise OrderError('کد میز نامعتبر است.')

        order, created = create_order(
            store,
            items=data.get('items'),
            order_type=data.get('order_type'),
            payment_method=data.get('payment_method'),
            customer_name=clean_plain_text(data.get('customer_name') or '', max_length=120, multiline=False),
            phone=clean_plain_text(data.get('phone') or '', max_length=20, multiline=False),
            address=clean_plain_text(data.get('address', ''), max_length=500),
            note=clean_plain_text(data.get('note', ''), max_length=1000),
            table=table,
            idempotency_key=data.get('idempotency_key', ''),
            coupon_code=clean_plain_text(data.get('coupon_code', '') or '', max_length=50, multiline=False),
            delivery_zone=data.get('delivery_zone') or None,
        )
        payload = {
            'ok': True,
            'created': created,
            'order_no': order.display_number,
            'total': int(order.total_amount),
            'status_url': _status_url(store, order),
            'payment_method': order.payment_method,
        }
        if order.payment_method == Order.PaymentMethod.ONLINE:
            try:
                payload['redirect_url'] = start_online_payment(order, request)
            except OrderError as exc:
                # The order is already committed; turning a gateway hiccup into
                # an error response would make the customer retry and create a
                # duplicate order. Send them to the status page instead, where
                # the retry-payment button can start the payment later.
                logger.warning('Payment start failed for order %s: %s', order.pk, exc)
                payload['warning'] = str(exc)
        return JsonResponse(payload)
    except OrderError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception:
        logger.exception('Unexpected error while creating order for %s', store.slug)
        return JsonResponse({'ok': False, 'error': 'خطایی در ثبت سفارش رخ داد؛ لطفاً دوباره تلاش کنید.'}, status=500)


@require_POST
def validate_coupon(request, slug=None):
    """Read-only coupon check for the public checkout sheet.

    Validates the entered code against the current cart and returns the
    previewed discount. It never places an order and never consumes a slot.
    """
    store = _tenant(request)
    try:
        data = _json(request)
        limited = _rate_limited(request, ['coupon_validate'], data.get('phone', ''))
        if limited:
            return limited
        quote = quote_cart(store, data.get('items') or [])
        coupon, discount = preview_coupon(
            store,
            data.get('coupon_code', ''),
            quote['items_amount'],
            quote['lines'],
            data.get('phone', ''),
        )
        return JsonResponse({
            'ok': True,
            'coupon': coupon.code,
            'discount': int(discount),
            'items_amount': int(quote['items_amount']),
            'total': int(max(Decimal('0'), quote['items_amount'] - discount)),
        })
    except (OrderError, CouponError) as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception:
        logger.exception('Unexpected error while validating coupon for %s', store.slug)
        return JsonResponse({'ok': False, 'error': 'بررسی کد تخفیف ناممکن بود؛ لطفاً دوباره تلاش کنید.'}, status=500)


@require_GET
def stock_check(request, slug=None):
    """Read-only stock snapshot for the public cart.

    The menu is rendered once, so its data-stock goes stale the moment another
    customer buys the last unit. The cart sheet re-checks here and marks the
    line ناموجود instead of letting checkout fail. Products that vanished from
    the published catalogue are reported as 0 (the order would be rejected
    anyway); unknown ids simply stay absent.
    """
    store = _tenant(request)
    try:
        limited = _rate_limited(request, ['stock_check'])
        if limited:
            return limited
        ids = []
        for bit in (request.GET.get('ids') or '').split(',')[:60]:
            bit = bit.strip()
            if bit.isdigit():
                ids.append(int(bit))
        stock = {}
        if ids:
            rows = Product.objects.filter(
                store=store, pk__in=ids, is_published=True,
            ).only('pk', 'stock')
            stock = {str(p.pk): (None if p.stock is None else int(p.stock)) for p in rows}
        return JsonResponse({'ok': True, 'stock': stock})
    except Exception:
        logger.exception('Stock snapshot failed for %s', store.slug)
        return JsonResponse({'ok': False, 'error': 'بررسی موجودی ناممکن بود.'}, status=500)


@require_POST
def start_payment(request, slug=None, token=None):
    store = _tenant(request)
    limited = _rate_limited(request, ['payment_recheck'])
    if limited:
        return limited
    order = get_object_or_404(Order, store=store, token=token)
    try:
        if order.payment_status == Order.PaymentStatus.PAID:
            return JsonResponse({'ok': True, 'redirect_url': _status_url(store, order)})
        return JsonResponse({'ok': True, 'redirect_url': start_online_payment(order, request)})
    except OrderError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)


def pay_callback(request, slug=None, token=None):
    """ZarinPal redirects the customer here; verify on the server (PRD 12.3)."""
    store = _tenant(request)
    order = get_object_or_404(Order, store=store, token=token)
    authority = request.GET.get('Authority', '')
    ok = False
    if request.GET.get('Status') == 'OK' and authority:
        try:
            ok = verify_online_payment(order, authority)
        except Exception:
            logger.exception('Payment verification callback failed for order %s', order.pk)
    url = _status_url(store, order) + ('?paid=1' if ok else '?paid=0')
    return redirect(url)


def order_status(request, slug=None, token=None):
    store = _tenant(request)
    order = get_object_or_404(
        Order.objects.select_related('table', 'payment').prefetch_related('items'),
        store=store, token=token,
    )
    payment = getattr(order, 'payment', None)
    # Review card: only a finished order, and one form per *product* (a
    # repeated line would otherwise demand the same review twice).
    review_items, seen = [], set()
    for item in order.items.all():
        if item.product_id and item.product_id not in seen:
            seen.add(item.product_id)
            review_items.append(item)
    return render(request, 'publicmenu/order_status.html', {
        'store': store,
        'order': order,
        'items': order.items.all(),
        'payment': payment,
        'just_paid': request.GET.get('paid') == '1',
        'pay_failed': request.GET.get('paid') == '0',
        'recheck_failed': request.GET.get('recheck') == '0',
        'reviewable': order.status in REVIEWABLE_STATUSES,
        'review_items': review_items,
        'existing_reviews': reviews_for_order(order),
        'product_ratings': product_ratings(store),
    })


@require_POST
def order_review(request, slug=None, token=None):
    """Save one product rating from the tracking page (JSON, token-gated)."""
    store = _tenant(request)
    order = get_object_or_404(Order, store=store, token=token)
    try:
        data = _json(request)
        review, created = submit_review(
            request, order,
            product_id=data.get('product_id'),
            rating=data.get('rating'),
            comment=clean_plain_text(data.get('comment', ''), max_length=1000),
        )
    except ReviewError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except RateLimitExceeded as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=429)
    except OrderError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception:
        logger.exception('Review submission failed for order %s', order.pk)
        return JsonResponse(
            {'ok': False, 'error': 'ثبت نظر ممکن نشد؛ لطفاً دوباره تلاش کنید.'},
            status=500,
        )

    summary = product_ratings(store).get(review.product_id, {'avg': 0, 'count': 0})
    return JsonResponse({
        'ok': True,
        'created': created,
        'rating': review.rating,
        'avg': summary['avg'],
        'count': summary['count'],
        'reviewed': review.rating,
    })


@require_GET
def order_receipt(request, slug=None, token=None):
    """Public, token-gated printable receipt/invoice for the customer.

    Same possession-based access as the tracking page (raw order UUID); the
    customer triggers a browser "print to PDF" (HTML print -> PDF). No
    server-side PDF dependency is involved.
    """
    store = _tenant(request)
    order = get_object_or_404(
        Order.objects.select_related('table', 'payment').prefetch_related('items'),
        store=store, token=token,
    )
    paper = (request.GET.get('paper') or '80').strip()
    return render(request, 'publicmenu/receipt.html', {
        'store': store,
        'order': order,
        'items': order.items.all(),
        'paper': paper if paper in ('58', '80', 'a4') else '80',
        'status_url': _status_url(store, order),
    })


@require_POST
def reservation_create(request, slug=None):
    store = _tenant(request)
    settings = StoreOrderSettings.get_for_store(store)
    if not settings.reservation_enabled:
        return JsonResponse({'ok': False, 'error': 'رزرو میز توسط این فروشگاه فعال نیست.'}, status=400)
    try:
        data = _json(request)
        limited = _rate_limited(request, ['reservation_create'], data.get('phone', ''))
        if limited:
            return limited
        reserve_date = parse_jalali_date(data.get('date', ''))
        reserve_time = parse_time(str(data.get('time', '')).strip())
        if reserve_date is None or reserve_time is None:
            raise OrderError('تاریخ یا ساعت رزرو نامعتبر است.')
        table_token = (data.get('table_token') or '').strip()
        table = store.tables.filter(qr_token=table_token).first() if table_token else None
        if table_token and table is None:
            raise OrderError('کد میز نامعتبر است.')

        reservation = create_reservation(
            store,
            customer_name=clean_plain_text(data.get('customer_name') or '', max_length=120, multiline=False),
            phone=clean_plain_text(data.get('phone') or '', max_length=20, multiline=False),
            reserve_date=reserve_date,
            reserve_time=reserve_time,
            party_size=data.get('party_size', 2),
            table=table,
            note=clean_plain_text(data.get('note', ''), max_length=1000),
        )
        return JsonResponse({'ok': True, 'id': reservation.pk})
    except OrderError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception:
        logger.exception('Unexpected error while creating reservation for %s', store.slug)
        return JsonResponse({'ok': False, 'error': 'خطایی در ثبت رزرو رخ داد؛ لطفاً دوباره تلاش کنید.'}, status=500)


@require_POST
def recheck_payment(request, slug=None, token=None):
    """Re-verify the saved authority when the gateway callback never arrived."""
    store = _tenant(request)
    limited = _rate_limited(request, ['payment_recheck'])
    if limited:
        return limited
    order = get_object_or_404(Order, store=store, token=token)
    payment = getattr(order, 'payment', None)
    authority = payment.authority if payment else ''
    ok = False
    if authority:
        try:
            ok = verify_online_payment(order, authority)
        except Exception:
            logger.exception('Manual payment recheck failed for order %s', order.pk)
    suffix = '?paid=1' if ok else '?recheck=0'
    return redirect(_status_url(store, order) + suffix)
