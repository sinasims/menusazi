"""Customer reviews: aggregation for the menu + validated submission (PRD).

Two rules keep the score honest:
  * only a *finished* order can be reviewed (``ready`` / ``completed``);
  * one review per (store, order, product) — re-submitting edits the old row,
    so nobody can inflate a product by repeating the same form.
"""
from django.db.models import Avg, Count

from apps.core.jalali import format_jalali
from apps.core.ratelimit import RateLimitExceeded, client_ip, consume

from .models import ProductReview

REVIEWABLE_STATUSES = frozenset({'ready', 'completed'})

MAX_COMMENT = 1000


class ReviewError(Exception):
    """A user-facing validation failure (400, safe to show verbatim)."""


def product_ratings(store):
    """``{product_id: {'avg': float, 'count': int}}`` from *visible* reviews.

    Hidden (moderated) reviews drop out of the public average immediately.
    """
    rows = (
        ProductReview.objects.filter(store=store, is_visible=True)
        .values('product_id')
        .annotate(avg=Avg('rating'), count=Count('id'))
    )
    return {
        row['product_id']: {'avg': round(float(row['avg']), 1), 'count': row['count']}
        for row in rows
    }


def reviews_for_order(order):
    """``{product_id: ProductReview}`` for the order's own (possibly edited) rows."""
    return {
        review.product_id: review
        for review in order.product_reviews.all()
    }


def _mask_name(name):
    """Public reviews show only the first character («س…») — never the full name."""
    name = (name or '').strip()
    if not name:
        return 'مشتری'
    return name[0] + '…'


def _public_row(row):
    return {
        'rating': row.rating,
        'comment': ' '.join(row.comment.split()),
        'name': _mask_name(row.order.customer_name if row.order_id else ''),
        'at': format_jalali(row.created_at),
    }


def latest_reviews(store, *, per_product=1, limit=600):
    """``{product_id: [{'rating', 'comment', 'name', 'at'}, ...]}``, newest first.

    Feeds the short quote preview on the menu cards. Only visible reviews with
    a comment take part, so a moderated comment leaves the cards as well as
    the public average.
    """
    rows = (
        ProductReview.objects.filter(store=store, is_visible=True)
        .exclude(comment='')
        .select_related('order')
        .order_by('-created_at')[:limit]
    )
    out = {}
    for row in rows:
        bucket = out.setdefault(row.product_id, [])
        if len(bucket) >= per_product:
            continue
        bucket.append(_public_row(row))
    return out


def product_review_payload(product, *, limit=100):
    """JSON payload for the «همهٔ نظرات» dialog: summary + visible reviews."""
    qs = ProductReview.objects.filter(product=product, store=product.store, is_visible=True)
    summary = qs.aggregate(avg=Avg('rating'), count=Count('id'))
    breakdown = {str(s): 0 for s in range(1, 6)}
    breakdown.update(
        {str(row['rating']): row['n'] for row in qs.values('rating').annotate(n=Count('id'))}
    )
    reviews = [
        _public_row(row)
        for row in qs.select_related('order').order_by('-created_at')[:limit]
    ]
    return {
        'ok': True,
        'product': {'id': product.pk, 'name': product.name},
        'summary': {
            'avg': round(float(summary['avg'] or 0), 1),
            'count': summary['count'] or 0,
            'breakdown': breakdown,
        },
        'reviews': reviews,
    }


def submit_review(request, order, *, product_id, rating, comment=''):
    """Create or update the customer's review. Returns ``(review, created)``."""
    if order.status not in REVIEWABLE_STATUSES:
        raise ReviewError('فقط سفارش‌های تحویل‌شده قابل نظردهی هستند.')

    try:
        product_id = int(product_id)
    except (TypeError, ValueError):
        raise ReviewError('محصول نامعتبر است.')
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        rating = 0
    if not 1 <= rating <= 5:
        raise ReviewError('امتیاز باید بین ۱ تا ۵ باشد.')

    comment = (comment or '').strip()
    if len(comment) > MAX_COMMENT:
        raise ReviewError(f'نظر حداکثر {MAX_COMMENT} نویسه است.')

    ordered_product_ids = set(
        order.items.filter(product__isnull=False).values_list('product_id', flat=True)
    )
    if product_id not in ordered_product_ids:
        raise ReviewError('این محصول در سفارش شما نیست.')

    # Same scope name as the panel throttle table in settings.RATE_LIMITS.
    consume('review_submit', client_ip(request))

    review, created = ProductReview.objects.update_or_create(
        store=order.store,
        order=order,
        product_id=product_id,
        defaults={'rating': rating, 'comment': comment},
    )
    return review, created


__all__ = [
    'MAX_COMMENT',
    'REVIEWABLE_STATUSES',
    'ReviewError',
    'product_ratings',
    'reviews_for_order',
    'submit_review',
    'RateLimitExceeded',
]
