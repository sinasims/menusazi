"""Receipt + kitchen display checks (PRD 16). Rolled back at the end."""
import os
import sys
import uuid
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.orders.services import create_order  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        owner = User.objects.get(phone='09111517705')
        product = Product.objects.filter(store=store, is_published=True).first()
        product.stock = 50
        product.save(update_fields=['stock'])

        client = Client()
        client.force_login(owner)

        board = client.get('/dashboard/orders/kitchen/')
        check('kitchen board opens', board.status_code == 200, str(board.status_code))
        board_html = board.content.decode()
        check('kitchen shows its nav link', 'آشپزخانه' in board_html)
        check('kitchen nav link is highlighted',
              '<a href="/dashboard/orders/kitchen/" class="nav-item nav-active">'
              in board_html)
        check('orders nav link is not highlighted on kitchen page',
              'href="/dashboard/orders/" class="nav-item nav-active"' not in board_html)

        order, _ = create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 2}],
            order_type='delivery', payment_method='cod',
            customer_name='تست چاپ', phone='09120000000', address='تهران',
            idempotency_key=f'print-{uuid.uuid4().hex}',
        )
        board = client.get('/dashboard/orders/kitchen/')
        html = board.content.decode()
        check('new active order appears in kitchen', order.order_no in html)

        receipt = client.get(f'/dashboard/orders/{order.pk}/receipt/')
        text = receipt.content.decode()
        check('receipt opens', receipt.status_code == 200)
        check('receipt has store name', store.name in text)
        check('receipt has order number', order.display_number in text)
        check('receipt has total', str(int(order.total_amount)) in text or 'تومان' in text)
        # CSP blocks inline onclick, so the button declares data-print and the
        # delegated listener is shipped by csp-actions.js in dashboard/base.html.
        check('receipt has print button',
              'data-print' in text and 'csp-actions.js' in text)
        check('receipt supports 58mm', '?paper=58' in text)

        status_page = client.get('/dashboard/orders/')
        status_html = status_page.content.decode()
        check('live asset version bumped', 'dashboard-live.js?v=20261130h' in status_html)
        check('orders list is a live-patch fragment', 'id="orders-rows"' in status_html)
        check('order controls carry live form hooks',
              'data-live-form="status"' in status_html
              and 'data-live-form="payment"' in status_html)
        check('kitchen actions carry a live hook', 'data-order-actions' in html)
        reservations_html = client.get(
            reverse('reservation_list')).content.decode()
        check('reservations list is a live-patch fragment',
              'id="reservations-rows"' in reservations_html)
        live_js = (Path(ROOT) / 'static' / 'src' / 'dashboard-live.js').read_text(
            encoding='utf-8')
        check('dashboard live updates never fetch or reload',
              'fetch(' not in live_js
              and 'window.location.reload' not in live_js
              and 'refreshInPlace' not in live_js
              and 'applyOrderPatch' in live_js
              and 'payment.status_changed' in live_js)
        check('dashboard live client rebuilds controls from WS options',
              'status_options' in live_js
              and 'payment_options' in live_js
              and 'delivery_options' in live_js
              and 'rebuildKitchenActions' in live_js
              and 'rebuildReservationForm' in live_js)
        check('legacy polling asset removed',
              not (Path(ROOT) / 'static' / 'src' / 'orders-live.js').exists())
        detail = client.get(f'/dashboard/orders/{order.pk}/').content.decode()
        check('only allowed transitions rendered',
              'پذیرفته شده' in detail and 'تکمیل شده' not in detail)

        raise Rollback()


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
