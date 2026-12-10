"""Seed realistic customer reviews so the menu / dialog display can be checked.

Every review gets its own *finished* (READY) order with one line — the same
shape the real OTP + order + review flow produces — and the rows are spread
over the last 30 days so «newest first» ordering and the Jalali dates are
visible in the «همهٔ نظرات» dialog and the staff panel.

Idempotent: each review's order number is a deterministic hash of
(product, index), so re-running the script adds nothing new.  Use --reset to
wipe earlier seed data (order_no prefix ``SEED``) first.

Run:  .venv\\Scripts\\python.exe -X utf8 scripts\\seed_reviews.py [--reset] [--per-product 5]
"""
import argparse
import hashlib
import os
import sys
import datetime as dt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db.models import Avg, Count  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.catalog.models import Product, ProductReview  # noqa: E402
from apps.orders.models import Order, OrderItem  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

PREFIX = 'SEED'

NAMES = [
    'علی رضایی', 'مریم احمدی', 'حسین کریمی', 'سارا محمدی', 'رضا قاسمی',
    'نیلوفر فرهادی', 'امیر حسینی', 'زهرا صادقی', 'پارسا نوری', 'الناز کاظمی',
    'بهرام توکلی', 'شیرین موسوی',
]

COMMENTS = [
    'خیلی خوب بود، دفعهٔ بعد هم سفارش می‌دم.',
    'قهوه عالی بود و خیلی سریع آماده شد.',
    'کیفیت نسبت به قیمت خیلی مناسب بود.',
    'اندازهٔ لیوان کمی کوچک بود، وگرنه طعم خوبی داشت.',
    'همیشه همین‌قدر خوب درمیاد.',
    'بسته‌بندی تمیز بود و خوب به دستم رسید.',
    'برای صبحانهٔ کاری عالی بود.',
    'شیرینی‌اش یک‌میلی زیاد بود، ولی دوستش داشتم.',
    'خیلی سریع آماده شد و اصلاً صف نبود.',
    'به نظرم بهترین گزینهٔ منوی کافه‌ست.',
    'تازه دم بود و عطر خوبی داشت.',
    'قیمتش نسبت به بقیهٔ جاها مناسب‌تره.',
    'معمولی بود، انتظار بیشتری داشتم.',
    'دفعهٔ بعد سفارش دوبل می‌دم!',
    'با دوستم هر دو پسندیدیم.',
    'عطر و طعم تازه‌ای داشت.',
    'به سلیقهٔ من نخورد، ولی ظاهر قشنگی داشت.',
    'کادو گرفتم و خیلی خوشش آمد.',
    'دمایش عالی بود؛ نه خیلی داغ بود نه سرد.',
    'پیشنهاد می‌کنم حتماً امتحان کنید.',
    'هر بار که میام یه چیز جدید امتحان می‌کنم.',
    'مناسب برای جلسات کاری بود.',
    'کیفیتش نسبت به هفتهٔ پیش بهتر شده بود.',
    'قیمتش به نسبت کیفیتش یک‌میلی بالاست.',
]

# Mostly happy scores with a realistic tail (a 3, a 2 and a 1 keep the
# per-star bars in the dialog interesting).
RATINGS = [5, 4, 5, 4, 5, 3, 5, 4, 5, 4, 3, 5, 4, 5, 2, 5, 4, 5, 3, 5, 4, 5, 1, 5]


def seed_order_no(product_pk, index):
    """Deterministic order number → the script never duplicates on re-run."""
    digest = hashlib.sha1(f'seed-review-{product_pk}-{index}'.encode('utf-8')).hexdigest()
    return PREFIX + digest[:10].upper()


def main():
    parser = argparse.ArgumentParser(description='Seed demo customer reviews.')
    parser.add_argument('--reset', action='store_true',
                        help='delete earlier SEED orders/reviews first')
    parser.add_argument('--per-product', type=int, default=5,
                        help='reviews to create for each published product')
    args = parser.parse_args()

    store = Store.objects.filter(status=Store.Status.ACTIVE, slug='cafe').first()
    if store is None:
        store = Store.objects.filter(status=Store.Status.ACTIVE).first()
    if store is None:
        print('no active store — nothing to seed')
        return 1

    if args.reset:
        removed, _ = Order.objects.filter(order_no__startswith=PREFIX).delete()
        print(f'reset: removed {removed} rows (orders + reviews + items)')

    products = list(
        store.products.filter(is_published=True).order_by('sort', 'name')
    )
    if not products:
        print('no published products — nothing to seed')
        return 1

    existing = set(
        Order.objects.filter(order_no__startswith=PREFIX)
        .values_list('order_no', flat=True)
    )
    created_orders = 0
    now = timezone.now()

    for product in products:
        for index in range(args.per_product):
            order_no = seed_order_no(product.pk, index)
            if order_no in existing:
                continue
            rating = RATINGS[(product.pk * 3 + index) % len(RATINGS)]
            comment = COMMENTS[(product.pk + index * 5) % len(COMMENTS)]
            name = NAMES[(product.pk * 7 + index) % len(NAMES)]

            order = Order.objects.create(
                store=store, order_no=order_no, order_type=Order.OrderType.PICKUP,
                customer_name=name, phone='09123456789',
                payment_method=Order.PaymentMethod.COD, status=Order.Status.READY,
                idempotency_key='seed-review-' + order_no,
            )
            OrderItem.objects.create(
                order=order, product=product, product_name=product.name,
                unit_price=product.effective_price, quantity=1,
                line_total=product.effective_price,
            )
            review = ProductReview.objects.create(
                store=store, product=product, order=order,
                rating=rating, comment=comment,
            )
            # Spread the rows over the last 30 days (auto_now_add ignores
            # any value passed to create()).
            days_ago = (product.pk * 3 + index * 4) % 30
            ProductReview.objects.filter(pk=review.pk).update(
                created_at=now - dt.timedelta(days=days_ago, hours=index + 1)
            )
            created_orders += 1

    total = ProductReview.objects.filter(store=store, is_visible=True).count()
    print(f'store: {store.slug} · products: {len(products)} · '
          f'new reviews: {created_orders} · visible total: {total}')
    stats = (
        ProductReview.objects.filter(store=store, is_visible=True)
        .values('product_id', 'product__name')
        .annotate(n=Count('id'), avg=Avg('rating'))
        .order_by('-n')
    )
    for row in stats:
        print(f"  {row['product__name'][:28]:30} {row['n']:>2} نظر  "
              f"میانگین {row['avg']:.1f}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
