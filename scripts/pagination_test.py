"""Pagination of the store order list and the kitchen board.

Runs inside one transaction and rolls everything back (demo data untouched).
"""
import os
import re
import sys
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.paginator import Paginator  # noqa: E402
from django.db import transaction  # noqa: E402
from django.template.loader import render_to_string  # noqa: E402
from django.test import Client, RequestFactory  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.orders.models import Order  # noqa: E402
from apps.orders.services import create_order, set_order_status  # noqa: E402
from apps.dashboard.pagination import _page_links  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


class FakeGateway:
    def __init__(self, *args, **kwargs):
        pass

    def request_payment(self, **kwargs):
        return {'authority': 'STESTPAGE00000000000000000000000', 'code': 100, 'fee': 0}

    def start_url(self, authority):
        return 'https://sandbox.zarinpal.com/pg/StartPay/' + authority

    def verify(self, amount, authority):
        return {'ok': False, 'raw': {}}


def new_order(store, product):
    with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
        return create_order(
            store, items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='delivery', payment_method='cod', customer_name='تست صفحهبندی',
            phone='09120007777', address='تهران',
            idempotency_key=f'pagination-{uuid4().hex}',
        )[0]


def count_list_rows(html):
    return len(re.findall(r'href="/dashboard/orders/\d+/"', html))


def count_kitchen_cards(html):
    return html.count('<article data-order-id=')


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        product = Product.objects.filter(store=store, is_published=True).first()
        product.stock = 200
        product.save(update_fields=['stock'])
        owner = get_user_model().objects.get(phone='09111517705')
        client = Client()
        client.force_login(owner)

        # Extra orders so both pages are definitely populated.
        extra = [new_order(store, product) for _ in range(25)]
        for order in extra[:15]:
            set_order_status(order, Order.Status.ACCEPTED, note='تست صفحهبندی')

        # 1. Order list: 20 rows per page, second page + filter preservation.
        awaiting = store.orders.filter(
            status=Order.Status.AWAITING_ACCEPTANCE).count()
        first = client.get('/dashboard/orders/')
        second = client.get('/dashboard/orders/?page=2')
        check('order list page 1 shows 20 rows',
              first.status_code == 200 and count_list_rows(first.content.decode()) == 20,
              str(count_list_rows(first.content.decode())))
        check('order list page 2 shows the next 20 rows',
              second.status_code == 200
              and count_list_rows(second.content.decode()) == 20,
              str(count_list_rows(second.content.decode())))
        check('order list shows paging summary',
              'صفحهٔ ۱ از' in first.content.decode()
              and 'صفحهٔ ۲ از' in second.content.decode())
        check('order list page 2 has a working previous link',
              'page=1' in second.content.decode() and 'صفحه قبل' in second.content.decode())

        filtered = client.get(
            '/dashboard/orders/?status=awaiting_acceptance&page=2')
        filtered_html = filtered.content.decode()
        check('page links preserve the status filter',
              filtered.status_code == 200
              and 'status=awaiting_acceptance' in filtered_html
              and 'page=1' in filtered_html)
        check('active filter still limits the rows',
              count_list_rows(filtered_html) == min(20, max(0, awaiting - 20)),
              str(count_list_rows(filtered_html)))

        filtered_ids = [int(x) for x in re.findall(
            r'href="/dashboard/orders/(\d+)/"', filtered_html)]
        check('filtered page 2 exposes inline forms', bool(filtered_ids))
        inline_r = client.post('/dashboard/orders/', {
            'form': 'status', 'order_id': filtered_ids[0],
            f'status-{filtered_ids[0]}-status': Order.Status.ACCEPTED,
            'back': 'awaiting_acceptance', 'page': '2',
        })
        check('inline status update keeps filter and page',
              inline_r.status_code == 302
              and inline_r['Location'] == '/dashboard/orders/?status=awaiting_acceptance&page=2',
              inline_r.get('Location', ''))

        bad_page = client.get('/dashboard/orders/?page=xyz')
        check('invalid page number falls back to page 1',
              bad_page.status_code == 200
              and count_list_rows(bad_page.content.decode()) == 20)
        far_page = client.get('/dashboard/orders/?page=9999')
        far_html = far_page.content.decode()
        check('out-of-range page falls back to the last page',
              far_page.status_code == 200
              and count_list_rows(far_html) > 0
              and 'صفحه بعد' not in far_html
              and 'صفحه قبل' in far_html)

        # 2. Kitchen board: 12 cards per page and back field keeps the page.
        active = store.orders.filter(status__in=[
            Order.Status.AWAITING_ACCEPTANCE, Order.Status.ACCEPTED,
            Order.Status.PREPARING, Order.Status.READY,
        ]).count()
        kitchen1 = client.get('/dashboard/orders/kitchen/')
        kitchen2 = client.get('/dashboard/orders/kitchen/?page=2')
        check('kitchen page 1 shows 12 cards',
              kitchen1.status_code == 200
              and count_kitchen_cards(kitchen1.content.decode()) == 12,
              str(count_kitchen_cards(kitchen1.content.decode())))
        check('kitchen page 2 shows the next 12 cards',
              kitchen2.status_code == 200
              and count_kitchen_cards(kitchen2.content.decode()) == min(12, max(0, active - 12)),
              str(count_kitchen_cards(kitchen2.content.decode())))
        check('kitchen status button remembers page 2',
              'name="back" value="/dashboard/orders/kitchen/?page=2"'
              in kitchen2.content.decode())

        # Post one of page 2's cards and verify it lands back on page 2.
        ids = [int(x) for x in re.findall(
            r'/dashboard/orders/(\d+)/status/', kitchen2.content.decode())]
        check('kitchen page 2 exposes a status form', bool(ids), str(ids[:3]))
        if ids:
            r = client.post(f'/dashboard/orders/{ids[0]}/status/', {
                'status': Order.Status.PREPARING,
                'back': '/dashboard/orders/kitchen/?page=2',
            })
            check('kitchen status change returns to the same page',
                  r.status_code == 302
                  and r['Location'] == '/dashboard/orders/kitchen/?page=2',
                  r.get('Location', ''))

        # 3. Compact numbered links for large page counts.
        links = _page_links(SimpleNamespace(num_pages=12), 6)
        check('many pages collapse into ellipsis groups',
              links == [1, None, 5, 6, 7, None, 12], str(links))
        small = _page_links(SimpleNamespace(num_pages=3), 1)
        check('small page counts show every number', small == [1, 2, 3], str(small))
        big = Paginator(list(range(240)), 20)
        rendered = render_to_string('dashboard/partials/pagination.html', {
            'page_obj': big.get_page(6), 'page_links': _page_links(big, 6),
        }, request=RequestFactory().get('/dashboard/orders/'))
        check('ellipsis and first/last links render in the partial',
              '…' in rendered and '?page=1' in rendered and '?page=12' in rendered
              and 'aria-current="page"' in rendered)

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
