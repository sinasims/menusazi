"""Verification suite for customer reviews + menu rating display."""
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402
from apps.catalog.models import Product, ProductReview  # noqa: E402
from apps.orders.models import Order, OrderItem  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:56} {detail}')


store = Store.objects.filter(status=Store.Status.ACTIVE, slug='cafe').first()
if store is None:
    store = Store.objects.filter(status=Store.Status.ACTIVE).first()
check('active store exists', store is not None, store.slug if store else '')
client = Client()
product = Product.objects.filter(store=store, is_published=True).first()
check('published product exists', product is not None, str(product.pk) if product else '')

# Clean slate from earlier crashed runs of this suite. Demo data seeded by
# scripts/seed_reviews.py is left alone — every assertion below is written
# relative to what is visible *right now*, so the suite stays exact without
# eating the showcase reviews.
Order.objects.filter(order_no__startswith='RV').delete()
Order.objects.filter(order_no__startswith='SMK').delete()
ProductReview.objects.filter(order__order_no__startswith='RV').delete()
ProductReview.objects.filter(order__order_no__startswith='SMK').delete()

# ------------------------------------------------------------------ status page
reviewable_order = Order.objects.create(
    store=store, order_no='RV' + uuid.uuid4().hex[:8], order_type=Order.OrderType.PICKUP,
    customer_name='مشتری تستی', phone='09120000000',
    payment_method=Order.PaymentMethod.COD, status=Order.Status.READY,
    idempotency_key='rev-test-1' + uuid.uuid4().hex[:8],
)
OrderItem.objects.create(
    order=reviewable_order, product=product, product_name=product.name,
    unit_price=product.effective_price, quantity=1, line_total=product.effective_price,
)
status_url = f'/m/{store.slug}/order/{reviewable_order.token}/status/'
html = client.get(status_url).content.decode('utf-8')
check('status page offers the review form when ready', 'id="review"' in html)
check('status page renders star rating inputs', 'rv-stars' in html and 'rv-star' in html)
check('status page lists the ordered product', product.name in html)

not_reviewable = Order.objects.create(
    store=store, order_no='RV' + uuid.uuid4().hex[:8], order_type=Order.OrderType.PICKUP,
    customer_name='مشتری تستی', phone='09120000000',
    payment_method=Order.PaymentMethod.COD, status=Order.Status.ACCEPTED,
    idempotency_key='rev-test-2' + uuid.uuid4().hex[:8],
)
html2 = client.get(f'/m/{store.slug}/order/{not_reviewable.token}/status/').content.decode('utf-8')
check('status page hides the review form before delivery',
      'id="review"' not in html2, str(not_reviewable.status))


def submit(token, payload):
    return client.post(
        f'/m/{store.slug}/order/{token}/review/',
        data=json.dumps(payload), content_type='application/json',
    )


baseline = ProductReview.objects.filter(
    store=store, product=product, is_visible=True,
).count()  # seeded demo reviews may already exist for this product

resp = submit(reviewable_order.token, {'product_id': product.pk, 'rating': 5, 'comment': 'عالی بود!'})
data = resp.json() if resp.status_code == 200 else {}
check('review submits ok for a delivered order', resp.status_code == 200 and data.get('ok'),
      f'{resp.status_code} {data}')
check('first review reports created', data.get('created') is True, str(data))
check('review summary counts the new review',
      data.get('count') == baseline + 1, f"{data.get('count')} vs {baseline}+1")

review = ProductReview.objects.filter(order=reviewable_order, product=product).first()
check('review row persisted', review is not None and review.rating == 5,
      str(review.rating) if review else 'missing')
check('review comment persisted', (review.comment if review else '') == 'عالی بود!', str(review.comment if review else ''))

resp = submit(reviewable_order.token, {'product_id': product.pk, 'rating': 2, 'comment': ''})
data = resp.json() if resp.status_code == 200 else {}
check('re-submitting the same line edits instead of duplicating',
      resp.status_code == 200 and data.get('created') is False
      and data.get('count') == baseline + 1,
      f"created={data.get('created')} count={data.get('count')}")
check('edited review carries the new rating',
      ProductReview.objects.filter(order=reviewable_order, product=product).first().rating == 2)

bad = submit(reviewable_order.token, {'product_id': product.pk, 'rating': 9})
check('rating above five is rejected', bad.status_code == 400 and bad.json().get('ok') is False,
      bad.json().get('error', ''))
unknown = submit(reviewable_order.token, {'product_id': 999999, 'rating': 3})
check('unknown product in order is rejected', unknown.status_code == 400, str(unknown.status_code))

resp2 = submit(not_reviewable.token, {'product_id': product.pk, 'rating': 4})
check('review before delivery is rejected', resp2.status_code == 400, str(resp2.status_code))

# ------------------------------------------------------------------ menu display
html = client.get(f'/m/{store.slug}/').content.decode('utf-8')
check('menu renders the rating chip', 'mlx-rating' in html)
check('menu renders the star icon', '#i-star' in html)
check('menu exposes the rating in the modal slot path', 'id="pm-meta"' in html)
check('menu loads the rating-aware styles', 'menu-lux.css?v=20261204m' in html, 'menu-lux.css?v=20261204m')

hidden_review = ProductReview.objects.filter(order=reviewable_order, product=product).first()
from apps.catalog.reviews import product_ratings  # noqa: E402
from django.db.models import Avg, Count as RowCount  # noqa: E402

visible_before = dict(product_ratings(store).get(product.pk, {'avg': 0, 'count': 0}))
hidden_review.is_visible = False
hidden_review.save(update_fields=['is_visible'])
hidden_now = dict(product_ratings(store).get(product.pk, {'avg': 0, 'count': 0}))
check('hidden review drops out of the aggregation',
      hidden_now.get('count', 0) == visible_before.get('count', 0) - 1,
      f"{visible_before} -> {hidden_now}")
visible_review = ProductReview.objects.filter(order=reviewable_order, product=product).first()
visible_review.is_visible = True
visible_review.save(update_fields=['is_visible'])
html = client.get(f'/m/{store.slug}/').content.decode('utf-8')
check('visible review surfaces on the menu', 'mlx-rating' in html)

# ------------------------------------- display: card data + product dialog
review.comment = 'قهوهٔ عالی بود!'
review.save(update_fields=['comment'])
html = client.get(f'/m/{store.slug}/').content.decode('utf-8')
js = open(os.path.join(ROOT, 'static', 'src', 'menu-reviews.js'), encoding='utf-8').read()
check('card no longer renders a review quote', 'mlx-reviewpreview' not in html)
check('card publishes the quote as data for the dialog', 'data-review-quote=' in html
      and 'قهوهٔ عالی بود!' in html)
check('card still shows the compact rating chip', 'mlx-rating' in html)
check('product dialog renders the latest review quote', 'pm-reviewquote' in js)
check('product dialog offers the all-reviews button',
      'data-reviews-open' in js and 'aria-controls' in js and 'reviews-modal' in js)
check('menu ships the all-reviews dialog', 'id="reviews-modal"' in html)
check('product modal carries the rating slot', 'id="pm-rating"' in html)
check('cards publish rating data for the modal', 'data-rating-count=' in html)
check('menu loads the reviews script', 'menu-reviews.js?v=20261205b' in html,
      'menu-reviews.js?v=20261205b')

url = f'/m/{store.slug}/product/{product.pk}/reviews/'
check('review list url resolves',
      reverse('menu_product_reviews', kwargs={'slug': store.slug, 'product_id': product.pk}) == url,
      reverse('menu_product_reviews', kwargs={'slug': store.slug, 'product_id': product.pk}))
resp = client.get(url)
data = resp.json() if resp.status_code == 200 else {}
check('review list endpoint answers 200', resp.status_code == 200, str(resp.status_code))
expected = ProductReview.objects.filter(
    store=store, product=product, is_visible=True,
).aggregate(avg=Avg('rating'), n=RowCount('id'))
check('payload reports ok with the visible reviews',
      data.get('ok') is True and data.get('summary', {}).get('count', 0) >= 1,
      str(data.get('summary')))
check('payload count matches the visible rows',
      data.get('summary', {}).get('count') == expected['n'],
      f"{data.get('summary', {}).get('count')} vs {expected['n']}")
check('payload averages the visible rows',
      abs(float(data.get('summary', {}).get('avg', 0)) - round(float(expected['avg']), 1)) < 1e-9,
      str(data.get('summary')))
breakdown = data.get('summary', {}).get('breakdown', {})
check('payload breakdown sums to the count',
      sum(int(v) for v in breakdown.values()) == expected['n'], str(breakdown))
check('payload counts the 2-star test review', int(breakdown.get('2', 0)) >= 1, str(breakdown))
check('payload returns the comment',
      any(r.get('comment') == 'قهوهٔ عالی بود!' for r in data.get('reviews') or []),
      str([r.get('comment') for r in (data.get('reviews') or [])[:3]]))
check('payload masks the customer name',
      (data.get('reviews') or [{}])[0].get('name', '').endswith('…'),
      str(data.get('reviews')[:1]))
check('payload dates are jalali text',
      bool((data.get('reviews') or [{}])[0].get('at', '')), str((data.get('reviews') or [{}])[:1]))
check('unknown product answers 404',
      client.get(f'/m/{store.slug}/product/999999/reviews/').status_code == 404)
check('the review list is GET-only', client.post(url, data={}).status_code == 405,
      str(client.post(url, data={}).status_code))

# A moderated review must vanish from the dialog *and* the card quote data.
before_n = data.get('summary', {}).get('count')
review.is_visible = False
review.save(update_fields=['is_visible'])
data = client.get(url).json()
check('hidden review leaves the payload',
      data.get('summary', {}).get('count') == before_n - 1
      and not any(r.get('comment') == 'قهوهٔ عالی بود!' for r in data.get('reviews') or []),
      f"{before_n} -> {data.get('summary', {}).get('count')}")
html = client.get(f'/m/{store.slug}/').content.decode('utf-8')
check('hidden review leaves the card quote data', 'قهوهٔ عالی بود!' not in html,
      'the moderated comment must not reach any data-* attribute')
review.is_visible = True
review.save(update_fields=['is_visible'])

# ------------------------------------------------------------------ panel wiring
check('panel url for reviews resolves', reverse('catalog_review_list') == '/dashboard/menu/reviews/',
      reverse('catalog_review_list'))
check('panel toggle url resolves', reverse('catalog_review_toggle', args=[review.pk]) ==
      f'/dashboard/menu/reviews/{review.pk}/toggle/', reverse('catalog_review_toggle', args=[review.pk]))

# Leave the demo database clean: these orders are scratch data for this suite,
# while scripts/seed_reviews.py owns the showcase review rows (SEED prefix).
Order.objects.filter(order_no__startswith='RV').delete()
Order.objects.filter(order_no__startswith='SMK').delete()

print(f'{sum(1 for r in results if r)}/{len(results)} checks passed')
if not all(results):
    sys.exit(1)
