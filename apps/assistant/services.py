"""Deterministic, free, offline assistant (PRD 20–21).

No LLM, no network, no external API: every answer is built from the tenant's
own published catalog and the read-only analytics services. Business data is
never written here — the only model this module touches is ``AssistantUsage``.

Customer suggestions use ``Product.effective_price`` and the stored
``tags`` / ``allergens`` fields (normalised defensively because legacy rows may
hold plain strings or stringified lists). Missing data is never guessed: prices,
allergens, prep times and stock are mentioned only when actually stored.
"""
import re
from datetime import datetime, time, timedelta

from django.utils import timezone

from apps.analytics.services import (
    daily_sales,
    repeat_customers,
    slow_products,
    top_products,
    unpaid_order_count,
)
from apps.catalog.utils import normalize_terms
from apps.orders.models import Order

from .models import AssistantUsage

DAILY_LIMIT = 50

CHANGE_REQUEST_MESSAGE = (
    'تغییر قیمت، حذف محصول و سایر تغییرات فقط با تأیید صریح و از طریق پنل '
    'فروشگاه امکانپذیر است. دستیار فقط اطلاعات را میخواند و تغییری اعمال نمیکند.'
)
LIMIT_MESSAGE = (
    'سقف مصرف روزانه دستیار برای این کاربر پر شده است. لطفاً فردا دوباره تلاش کنید.'
)

_DIGIT_MAP = str.maketrans({
    **{src: str(index) for index, src in enumerate('۰۱۲۳۴۵۶۷۸۹')},
    **{src: str(index) for index, src in enumerate('٠١٢٣٤٥٦٧٨٩')},
})

_MODIFICATION_PATTERNS = (
    r'تغییر\s*(قیمت|موجودی|نام|دسته|منو|محصول)',
    r'(قیمت|موجودی|محصول|منو|دسته)\s*(رو|را)?\s*'
    r'(عوض|تغییر|کم|زیاد|حذف|پاک|ویرایش|آپدیت|به.?روز)\s*(کن|شود|کرد|ده)',
    r'(حذف|ویرایش|پاک\s*کردن)\s*(محصول|قیمت|منو|دسته|آیتم)',
    r'\b(delete|remove|change|update|edit|set|increase|decrease)\b'
    r'.*\b(price|product|menu|stock|item)\b',
)

_PRICE_KEYS = ('قیمت', 'چقدر', 'چند', 'مبلغ')
_CHEAP_KEYS = ('ارزان', 'اقتصادی', 'کمترین', 'مقرون', 'تخفیف', 'پیشنهاد')
_POPULAR_KEYS = ('پرفروش', 'محبوب', 'پرطرفدار')
_ALLERGEN_KEYS = ('آلرژن', 'حساسیت', 'گردو', 'شیر', 'مغز')
_ORDER_KEYS = ('سفارش', 'ثبت', 'چگونه', 'چطور', 'راهنما')


class AssistantLimitExceeded(Exception):
    """Raised when a user's daily assistant quota is exhausted."""

    def __init__(self, message=LIMIT_MESSAGE):
        super().__init__(message)
        self.message = message


def _normalize_digits(value):
    return str(value or '').translate(_DIGIT_MAP)


def _terms(value):
    """Legacy-safe list of tags / allergens (strings, JSON lists, nested text)."""
    try:
        return normalize_terms(value)
    except (TypeError, ValueError):
        return []


def _product_terms(product, field):
    return _terms(getattr(product, field, None))


def _money(value):
    """Real stored price as a plain integer string (no invented formatting)."""
    try:
        return str(int(value or 0))
    except (TypeError, ValueError):
        return '0'


def _price(product):
    value = getattr(product, 'effective_price', None)
    if value is None:
        sale_price = getattr(product, 'sale_price', None)
        value = sale_price if sale_price is not None and sale_price > 0 else getattr(product, 'price', 0)
    return int(value or 0)


def _extract_budget(query, budget=None):
    """Smallest positive number found in the explicit budget or the question."""
    candidates = []
    for raw in (budget, query):
        text = _normalize_digits(raw)
        for number in re.findall(r'\d[\d,،]*', text):
            cleaned = number.replace(',', '').replace('،', '')
            if cleaned:
                value = int(cleaned)
                if value > 0:
                    candidates.append(value)
    return min(candidates) if candidates else None


def _is_modification_request(query):
    text = _normalize_digits(query).lower().strip()
    return any(re.search(pattern, text) for pattern in _MODIFICATION_PATTERNS)


def refuse_modification():
    """Fixed, read-only answer for any change request."""
    return {'answer': CHANGE_REQUEST_MESSAGE, 'products': []}


def _public_products(store):
    """Published catalog of this store; out-of-stock items sort last."""
    products = list(
        store.products.filter(is_published=True)
        .select_related('category')
        .order_by('sort', 'name')
    )
    products.sort(key=lambda item: (
        1 if getattr(item, 'stock', None) == 0 else 0,
        item.sort,
        item.name,
    ))
    return products


def _describe(product):
    """One deterministic menu line, using only stored values."""
    line = f'• {product.name}: {_money(_price(product))} تومان'

    prep = getattr(product, 'prep_time_minutes', None)
    if prep:
        line += f' | زمان آمادهسازی: {int(prep)} دقیقه'

    allergens = _product_terms(product, 'allergens')
    if allergens:
        line += f' | آلرژنها: {", ".join(allergens)}'

    tags = _product_terms(product, 'tags')
    if tags:
        line += f' | برچسبها: {", ".join(tags)}'

    stock = getattr(product, 'stock', None)
    if stock == 0:
        line += ' | موجودی اعلامشده: صفر'
    return line


def suggest_for_customer(store, query, budget=None):
    """Answer a menu question. Always read-only and tenant-scoped.

    Returns ``{'answer': str, 'products': [Product, ...]}``. Prices, tags,
    allergens, prep times and stock come exclusively from the stored catalog.
    """
    query = str(query or '').strip()
    if _is_modification_request(query):
        return refuse_modification()

    products = _public_products(store)
    if not products:
        return {
            'answer': 'در حال حاضر محصولی در منوی منتشرشده فروشگاه وجود ندارد.',
            'products': [],
        }

    text = _normalize_digits(query).lower()
    cheap = any(key in text for key in _CHEAP_KEYS)
    popular = any(key in text for key in _POPULAR_KEYS)
    allergen_question = any(key in text for key in _ALLERGEN_KEYS)
    order_question = any(key in text for key in _ORDER_KEYS)
    price_question = any(key in text for key in _PRICE_KEYS)

    name_matches = [
        product for product in products
        if any(
            len(word) >= 3 and word in text
            for word in str(product.name).lower().split()
        )
    ]
    limit = _extract_budget(query, budget)

    if limit is not None:
        affordable = [product for product in products if _price(product) <= limit]
        if affordable:
            chosen = _rank(affordable, popular, cheap, name_matches)[:3]
            intro = f'براساس بودجه {limit} تومان، این گزینهها از منوی فروشگاه موجودند:'
        else:
            chosen = sorted(products, key=_price)[:3]
            intro = (
                f'هیچ محصول منتشرشدهای با بودجه {limit} تومان یافت نشد. '
                'نزدیکترین گزینهها براساس قیمت ثبتشده:'
            )
    elif name_matches:
        chosen = _rank(name_matches, popular, cheap, name_matches)[:3]
        intro = 'در منوی منتشرشده فروشگاه این محصولات یافت شدند:'
    elif popular:
        chosen = _rank(products, True, cheap, name_matches)[:3]
        intro = 'محصولاتی که در فروشگاه بهعنوان محبوب علامت خوردهاند:'
    elif cheap:
        chosen = sorted(products, key=lambda item: (_price(item), item.name))[:3]
        intro = 'مقرونبهصرفهترین گزینههای منوی فروشگاه:'
    else:
        chosen = products[:3]
        intro = 'پیشنهادهایی از منوی منتشرشده فروشگاه:'

    lines = [intro]
    lines.extend(_describe(product) for product in chosen)
    if allergen_question:
        lines.append('اطلاعات آلرژنها فقط از دادههای ثبتشده فروشگاه خوانده شدهاند.')
    if order_question or price_question:
        lines.append('برای ثبت سفارش، محصول موردنظر را از منوی فروشگاه انتخاب کنید.')
    if not price_question and not order_question:
        lines.append('قیمتها و موجودیها همان مقادیر ثبتشده فروشگاه هستند.')

    return {'answer': '\n'.join(lines), 'products': chosen}


def _rank(products, popular, cheap, name_matches):
    """Stable, deterministic ordering used by the customer rules."""
    preferred_ids = {product.pk for product in name_matches}

    def key(product):
        tags = _product_terms(product, 'tags')
        is_popular = any(
            tag in ('محبوب', 'پرفروش', 'پرطرفدار') for tag in tags
        )
        return (
            0 if product.pk in preferred_ids else 1,
            0 if popular and is_popular else 1,
            _price(product) if cheap else 0,
            product.sort,
            product.name,
        )

    return sorted(products, key=key)


def _today_bounds():
    today = timezone.localdate()
    tz = timezone.get_current_timezone()
    start = datetime.combine(today, time.min, tzinfo=tz)
    end = datetime.combine(today + timedelta(days=1), time.min, tzinfo=tz)
    return start, end


def record_usage(store, user, scope=AssistantUsage.Scope.CUSTOMER, query=''):
    """Record one request and enforce the per-user daily cap (Asia/Tehran day).

    ``DAILY_LIMIT`` is a module constant so deployments/tests can override it
    without touching settings.
    """
    start, end = _today_bounds()
    used = AssistantUsage.objects.filter(
        store=store,
        user=user,
        created_at__gte=start,
        created_at__lt=end,
    ).count()
    if used >= DAILY_LIMIT:
        raise AssistantLimitExceeded()
    return AssistantUsage.objects.create(
        store=store,
        user=user,
        scope=scope,
        query=str(query or '')[:2000],
    )


def suggest_for_manager(store, user):
    """Read-only, rule-based insights for the store manager.

    Returns ``[{'kind', 'title', 'body'}, ...]``. Always contains a sales
    summary so the panel never renders an empty list. Usage is metered here
    because the manager call has an authenticated user.
    """
    record_usage(store, user, scope=AssistantUsage.Scope.MANAGER, query='')

    insights = []
    daily = daily_sales(store, 7)
    total = sum(day['total'] for day in daily)
    orders = sum(day['orders'] for day in daily)
    paid = sum(day['paid'] for day in daily)
    insights.append({
        'kind': 'sales_summary',
        'title': 'خلاصه فروش ۷ روز اخیر',
        'body': (
            f'مجموع فروش {total:,} تومان از {orders:,} سفارش ثبتشده است '
            f'که {paid:,} مورد پرداخت شدهاند.'
        ),
    })

    recent = sum(day['total'] for day in daily[-3:])
    earlier = sum(day['total'] for day in daily[:4])
    recent_avg = recent / 3
    earlier_avg = earlier / 4
    if earlier_avg and recent_avg < earlier_avg:
        drop = round((1 - recent_avg / earlier_avg) * 100)
        insights.append({
            'kind': 'sales_trend',
            'title': 'کاهش روند فروش',
            'body': (
                f'میانگین فروش ۳ روز اخیر {recent_avg:,.0f} تومان در برابر '
                f'{earlier_avg:,.0f} تومان در ۴ روز قبل است '
                f'(کاهش حدود {drop} درصد).'
            ),
        })
    elif total == 0:
        insights.append({
            'kind': 'sales_trend',
            'title': 'فروشهای اخیر',
            'body': 'در ۷ روز اخیر سفارش معتبری ثبت نشده است.',
        })

    top = top_products(store, 3)
    if top:
        insights.append({
            'kind': 'top_products',
            'title': 'محصولات پرفروش',
            'body': '، '.join(
                f'{item["name"]} ({item["qty"]:,} عدد)' for item in top
            ),
        })

    unsold = [item for item in slow_products(store, 8, days=30) if item['qty'] == 0]
    if unsold:
        insights.append({
            'kind': 'slow_products',
            'title': 'محصولات بدون فروش ۳۰ روز اخیر',
            'body': '، '.join(item['name'] for item in unsold[:5]),
        })

    low_stock = list(
        store.products.filter(
            stock__isnull=False, stock__lte=3,
        ).order_by('stock', 'name')[:5]
    )
    if low_stock:
        insights.append({
            'kind': 'low_stock',
            'title': 'موجودی کم',
            'body': '، '.join(
                f'{product.name} ({product.stock} عدد موجود)' for product in low_stock
            ),
        })

    unpaid = unpaid_order_count(store)
    if unpaid:
        insights.append({
            'kind': 'unpaid_orders',
            'title': 'سفارشهای پرداختشده',
            'body': f'{unpaid:,} سفارش معتبر هنوز پرداخت نشدهاند.',
        })

    repeats = repeat_customers(store)
    if repeats:
        insights.append({
            'kind': 'repeat_customers',
            'title': 'مشتریان تکراری',
            'body': (
                f'{len(repeats):,} شماره تماس بیش از یک سفارش معتبر ثبت کردهاند.'
            ),
        })

    return insights
