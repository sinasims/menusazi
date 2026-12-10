"""Integration checks for public ordering, payment and reservations."""
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from datetime import timedelta  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.orders.models import Order, Reservation  # noqa: E402
from apps.orders import services as order_services  # noqa: E402
from apps.tenants.models import Store, StoreMembership  # noqa: E402

# Prefer the seeded demo store; other active stores may be leftovers from
# manual funnel tests and have no products.
store = Store.objects.filter(status=Store.Status.ACTIVE, slug='cafe').first()
if store is None:
    store = Store.objects.filter(status=Store.Status.ACTIVE).first()
if not store:
    raise SystemExit('no active store found — run seed_dev.py first')
BASE = f'/m/{store.slug}/'
RUN = uuid.uuid4().hex[:8]
c = Client()
passed = 0
failed = 0


def check(label, condition, extra=''):
    global passed, failed
    if condition:
        passed += 1
        print(f'OK  {label} {extra}')
    else:
        failed += 1
        print(f'FAIL {label} {extra}')


# Prefer products with UNLIMITED stock: this script creates real, non-rolled
# back orders, and a limited-stock product would be drained by them (the
# reservation is only released when that order is eventually cancelled). This
# also keeps the script green when a manager keeps a demo product at stock 0/1.
products = list(store.products.filter(is_published=True, stock__isnull=True)[:2])
if len(products) < 2:
    products = list(store.products.filter(is_published=True)[:2])
check('demo products exist', len(products) >= 2)
items = [{'product_id': p.pk, 'quantity': 1} for p in products]

# Public menu advertises ordering + reservation.
r = c.get(BASE)
html = r.content.decode('utf-8')
check('menu render', r.status_code == 200)
check('cart button on menu', 'id="open-cart"' in html)
check('add-to-cart on menu', 'add-to-cart' in html)
check('reservation button on menu', 'id="open-reserve"' in html)

# Cash on delivery order.
r = c.post(BASE + 'order/', data=json.dumps({
    'items': items, 'order_type': 'delivery', 'payment_method': 'cod',
    'customer_name': 'تست سفارش', 'phone': '09120000000', 'address': 'تهران',
    'idempotency_key': f'cod-{RUN}',
}), content_type='application/json')
check('COD order created', r.status_code == 200 and r.json().get('ok'), r.content[:200])
if r.status_code == 200 and r.json().get('ok'):
    order = Order.objects.get(order_no=r.json()['order_no'].lstrip('#'))
    check('COD status awaiting acceptance', order.status == Order.Status.AWAITING_ACCEPTANCE)
    check('COD total matches server price',
          int(order.total_amount) == sum(int(p.effective_price) for p in products))
    status = c.get(r.json()['status_url'])
    check('public status page', status.status_code == 200)

# Idempotency — repeated key must not create another order.
before = Order.objects.count()
c.post(BASE + 'order/', data=json.dumps({
    'items': items, 'order_type': 'delivery', 'payment_method': 'cod',
    'customer_name': 'تست سفارش', 'phone': '09120000000', 'address': 'تهران',
    'idempotency_key': f'cod-{RUN}',
}), content_type='application/json')
check('idempotency prevented duplicate', Order.objects.count() == before)

# Online payment — keep the suite offline; the sandbox may be unreachable.
original_request = order_services.StoreZarinPalClient.request_payment
order_services.StoreZarinPalClient.request_payment = (
    lambda self, **kw: {'authority': f'S{uuid.uuid4().hex[:30]}', 'raw': {'code': 100}}
)
try:
    r = c.post(BASE + 'order/', data=json.dumps({
        'items': items, 'order_type': 'pickup', 'payment_method': 'online',
        'customer_name': 'تست پرداخت', 'phone': '09120000001',
        'idempotency_key': f'online-{RUN}',
    }), content_type='application/json')
finally:
    order_services.StoreZarinPalClient.request_payment = original_request
check('online order created', r.status_code == 200 and r.json().get('ok'), r.content[:200])
if r.status_code == 200 and r.json().get('ok'):
    data = r.json()
    order = Order.objects.get(order_no=data['order_no'].lstrip('#'))
    check('sandbox authority issued', str(order.payment.authority).startswith('S'),
          order.payment.authority)
    # Sandbox verify needs a completed sandbox payment; simulate the gateway
    # response here so our idempotent verification path is still exercised.
    original_verify = order_services.StoreZarinPalClient.verify
    order_services.StoreZarinPalClient.verify = lambda self, **kw: {
        'ok': True, 'ref_id': 'TESTREF123', 'raw': {'code': 100},
    }
    try:
        cb = c.get(BASE + f'pay/{order.token}/', {'Authority': order.payment.authority, 'Status': 'OK'})
    finally:
        order_services.StoreZarinPalClient.verify = original_verify
    check('payment callback redirects', cb.status_code == 302, cb.get('Location', ''))
    order.refresh_from_db()
    check('payment marked paid', order.payment_status == Order.PaymentStatus.PAID)
    check('paid online order is auto-accepted',
          order.status == Order.Status.ACCEPTED and order.accepted_at is not None,
          order.status)

# Reservation — use tomorrow so the "date must not be in the past" guard
# never fails as the calendar moves on.
r = c.post(BASE + 'reserve/', data=json.dumps({
    'customer_name': 'تست رزرو', 'phone': '09120000002',
    'date': (timezone.localdate() + timedelta(days=1)).isoformat(),
    'time': '19:30', 'party_size': 4, 'note': 'پنجره',
}), content_type='application/json')
check('reservation created', r.status_code == 200 and r.json().get('ok'), r.content[:200])

# Store panel pages — login as an actual member of the store.
owner_membership = store.memberships.filter(
    role=StoreMembership.Role.OWNER,
    status=StoreMembership.Status.ACTIVE,
).first()
user = owner_membership.user if owner_membership else \
    get_user_model().objects.get(phone='09111111111')
c.force_login(user)
for label, url in [
    ('orders panel', '/dashboard/orders/'),
    ('reservations panel', '/dashboard/orders/reservations/'),
    ('order settings panel', '/dashboard/orders/settings/'),
]:
    resp = c.get(url)
    check(label, resp.status_code == 200, str(resp.status_code))

if Order.objects.filter(idempotency_key=f'online-{RUN}').exists():
    o = Order.objects.get(idempotency_key=f'online-{RUN}')
    resp = c.get(reverse('order_detail', args=[o.pk]))
    check('order detail panel', resp.status_code == 200, str(resp.status_code))

print(f'\n{passed}/{passed + failed} checks passed.')
sys.exit(0 if failed == 0 else 1)
