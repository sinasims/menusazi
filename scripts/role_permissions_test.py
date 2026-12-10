"""Per-job store roles (PRD 4.3/4.5): capability gates, sidebar and API.

Runs inside one transaction and rolls everything back (demo data untouched).
"""
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from apps.api.permissions import can_manage  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.dashboard.permissions import can, can_set_order_status  # noqa: E402
from apps.delivery.models import Courier, Delivery  # noqa: E402
from apps.orders.models import Order  # noqa: E402
from apps.orders.services import create_order, set_order_status  # noqa: E402
from apps.tenants.models import Store, StoreMembership  # noqa: E402
from apps.tenants.views_dashboard import StaffInviteForm  # noqa: E402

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
        return {'authority': 'SROLETEST000000000000000000000', 'code': 100, 'fee': 0}

    def start_url(self, authority):
        return 'https://sandbox.zarinpal.com/pg/StartPay/' + authority

    def verify(self, amount, authority):
        return {'ok': False, 'raw': {}}


def new_cash_order(store, product, key):
    with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
        return create_order(
            store, items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='delivery', payment_method='cod', customer_name='تست نقش',
            phone='09120008888', address='تهران', idempotency_key=key,
        )[0]


def nav_of(html):
    start = html.find('<nav')
    end = html.find('</nav>')
    return html[start:end] if start >= 0 and end >= 0 else ''


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        owner = get_user_model().objects.get(phone='09111517705')
        owner_client = Client()
        owner_client.force_login(owner)

        roles = ('kitchen', 'cashier', 'waiter', 'courier')
        phones = dict(zip(roles, ('09138100001', '09138100002',
                                  '09138100003', '09138100004')))
        clients = {}
        users = {}
        for role, phone in phones.items():
            user, _ = get_user_model().objects.get_or_create(
                phone=phone, defaults={'is_active': True},
            )
            StoreMembership.objects.update_or_create(
                store=store, user=user,
                defaults={'role': role, 'status': StoreMembership.Status.ACTIVE},
            )
            client = Client()
            client.force_login(user)
            clients[role] = client
            users[role] = user

        # 1. Model + capability matrix.
        check('new roles are selectable choices',
              set(roles).issubset({r[0] for r in StoreMembership.Role.choices}))
        check('invite form offers every job role',
              set(roles).issubset(dict(StaffInviteForm.base_fields['role'].choices)))
        check('cashier owns payment capability; kitchen does not',
              can('cashier', 'payments.manage') and not can('kitchen', 'payments.manage'))
        check('waiter owns full order status; kitchen only preparing/ready',
              can('waiter', 'orders.status') and not can('kitchen', 'orders.status')
              and can_set_order_status('kitchen', 'preparing'))
        check('courier has no store-panel capability',
              not any(can('courier', c) for c in (
                  'orders.view', 'menu.manage', 'settings.manage', 'staff.manage')))

        # 2. Page access — hidden links are backed by real 403s.
        urls = {
            'dashboard': '/dashboard/',
            'orders': reverse('order_list'),
            'kitchen': reverse('kitchen_board'),
            'products': reverse('product_list'),
            'modifiers': reverse('modifier_list'),
            'inventory': reverse('inventory_ingredient_list'),
            'loyalty': reverse('loyalty_customer_list'),
            'analytics': reverse('analytics_report'),
            'tables': reverse('table_list'),
            'reservations': reverse('reservation_list'),
            'staff': reverse('staff_list'),
            'settings': reverse('store_settings'),
            'notifications': reverse('notification_settings'),
            'delivery': reverse('delivery_board'),
            'billing': reverse('billing_overview'),
        }
        expected = {
            'kitchen': {'dashboard', 'orders', 'kitchen', 'inventory'},
            'cashier': {'dashboard', 'orders', 'loyalty', 'analytics'},
            'waiter': {'dashboard', 'orders', 'kitchen', 'tables', 'reservations'},
        }
        for role in ('kitchen', 'cashier', 'waiter'):
            allowed = []
            denied = []
            for name, url in urls.items():
                code = clients[role].get(url).status_code
                (allowed if code == 200 else denied).append(name)
                if name in expected[role] and code != 200:
                    check(f'{role}: {name} should be reachable', False, str(code))
            check(f'{role}: only its own sections are reachable',
                  set(allowed) <= (expected[role] | {
                      'reservations', 'analytics', 'loyalty', 'inventory',
                  }) and not ({'products', 'modifiers', 'staff', 'settings',
                               'notifications', 'billing'} & set(allowed)),
                  f'allowed={sorted(allowed)}')

        check('kitchen: no menu / staff / settings / billing',
              all(clients['kitchen'].get(urls[n]).status_code == 403
                  for n in ('products', 'modifiers', 'staff', 'settings', 'billing')))
        check('cashier: no kitchen board / menu / settings / billing',
              all(clients['cashier'].get(urls[n]).status_code == 403
                  for n in ('kitchen', 'products', 'settings', 'billing')))
        check('waiter: no payments settings / staff / menu',
              all(clients['waiter'].get(urls[n]).status_code == 403
                  for n in ('staff', 'settings', 'products', 'billing')))
        check('legacy staff role keeps its previous pages',
              clients['kitchen'].get(urls['orders']).status_code == 200
              and owner_client.get(urls['staff']).status_code == 200)

        # 3. Courier goes straight to the assignment-only page.
        r = clients['courier'].get('/dashboard/')
        check('courier is redirected out of the store panel',
              r.status_code == 302 and r['Location'] == '/courier/',
              f'{r.status_code} {r.get("Location")}')
        check('courier page still opens for a courier login',
              clients['courier'].get('/courier/').status_code == 200)

        # 4. Sidebar follows the same capability table.
        kitchen_html = clients['kitchen'].get('/dashboard/').content.decode()
        cashier_html = clients['cashier'].get('/dashboard/').content.decode()
        waiter_html = clients['waiter'].get('/dashboard/').content.decode()
        kitchen_nav = nav_of(kitchen_html)
        cashier_nav = nav_of(cashier_html)
        waiter_nav = nav_of(waiter_html)
        check('kitchen sidebar: kitchen + inventory only',
              reverse('kitchen_board') in kitchen_nav
              and reverse('inventory_ingredient_list') in kitchen_nav
              and reverse('product_list') not in kitchen_nav
              and reverse('coupon_list') not in kitchen_nav
              and reverse('store_settings') not in kitchen_nav)
        check('cashier sidebar: loyalty/reports, no kitchen or settings',
              reverse('loyalty_customer_list') in cashier_nav
              and reverse('analytics_report') in cashier_nav
              and reverse('kitchen_board') not in cashier_nav
              and reverse('store_settings') not in cashier_nav)
        check('waiter sidebar: tables + reservations, no menu',
              reverse('table_list') in waiter_nav
              and reverse('reservation_list') in waiter_nav
              and reverse('product_list') not in waiter_nav)

        # 5. Server-side POST enforcement (not just hidden controls).
        product = Product.objects.filter(store=store, is_published=True).first()
        product.stock = 50
        product.save(update_fields=['stock'])
        for role in ('kitchen', 'cashier', 'waiter'):
            order = new_cash_order(store, product, f'roles-{role}-{uuid4().hex}')
            initial_status = order.status
            detail = clients[role].get(
                reverse('order_detail', kwargs={'order_id': order.pk}),
            ).content.decode()
            check(f'{role}: payment form visibility matches capability',
                  ('ذخیره پرداخت' in detail) == can(role, 'payments.manage'))
            check(f'{role}: status form visibility matches capability',
                  ('ذخیره وضعیت' in detail) == (
                      can(role, 'orders.status')
                      or can(role, 'orders.kitchen_status')
                  ))

            r = clients[role].post(
                reverse('order_set_status', kwargs={'order_id': order.pk}),
                {'status': 'accepted'},
            )
            order.refresh_from_db()
            check(f'{role}: order-status POST follows capability',
                  (r.status_code == 302 and order.status == 'accepted')
                  if can(role, 'orders.status')
                  else (r.status_code == 403 and order.status == initial_status),
                  f'{r.status_code}/{order.status}')

            r = clients[role].post(
                reverse('order_set_payment', kwargs={'order_id': order.pk}),
                {'payment_status': 'paid'},
            )
            order.refresh_from_db()
            check(f'{role}: payment-status POST follows capability',
                  (r.status_code == 302 and order.payment_status == 'paid')
                  if can(role, 'payments.manage')
                  else (r.status_code == 403 and order.payment_status == 'unpaid'),
                  f'{r.status_code}/{order.payment_status}')

        # Inline form on the list must be guarded too.
        inline = new_cash_order(store, product, f'roles-inline-{uuid4().hex}')
        initial_inline_status = inline.status
        clients['kitchen'].post(urls['orders'], {
            'form': 'status', 'order_id': inline.pk,
            f'status-{inline.pk}-status': 'accepted', 'back': '',
        })
        inline.refresh_from_db()
        check('kitchen cannot use the inline status form',
              inline.status == initial_inline_status, inline.status)

        # 5b. Kitchen may only advance an accepted order to preparing / ready.
        check('kitchen capability covers only preparing/ready',
              can_set_order_status('kitchen', 'preparing')
              and can_set_order_status('kitchen', 'ready')
              and not can_set_order_status('kitchen', 'accepted')
              and not can_set_order_status('kitchen', 'cancelled'))
        advancing = new_cash_order(store, product, f'roles-advance-{uuid4().hex}')
        set_order_status(advancing, Order.Status.ACCEPTED, note='تست آشپزخانه')
        board = clients['kitchen'].get(reverse('kitchen_board')).content.decode()
        check('kitchen board offers preparing but not acceptance',
              'value="preparing"' in board and 'value="accepted"' not in board)
        r = clients['kitchen'].post(
            reverse('order_set_status', kwargs={'order_id': advancing.pk}),
            {'status': 'preparing', 'back': ''},
        )
        advancing.refresh_from_db()
        check('kitchen can mark an accepted order preparing',
              r.status_code == 302 and advancing.status == 'preparing',
              f'{r.status_code}/{advancing.status}')
        r = clients['kitchen'].post(
            reverse('order_set_status', kwargs={'order_id': advancing.pk}),
            {'status': 'ready', 'back': ''},
        )
        advancing.refresh_from_db()
        check('kitchen can mark a preparing order ready',
              r.status_code == 302 and advancing.status == 'ready',
              f'{r.status_code}/{advancing.status}')
        denied = clients['kitchen'].post(
            reverse('order_set_status', kwargs={'order_id': advancing.pk}),
            {'status': 'accepted', 'back': ''},
        )
        advancing.refresh_from_db()
        check('kitchen still cannot accept an order',
              denied.status_code == 403 and advancing.status == 'ready',
              f'{denied.status_code}/{advancing.status}')
        check('403 page explains the denial in Persian',
              'دسترسی ندارید' in denied.content.decode())

        inline_advance = new_cash_order(
            store, product, f'roles-inline-advance-{uuid4().hex}')
        set_order_status(inline_advance, Order.Status.ACCEPTED, note='تست آشپزخانه')
        r = clients['kitchen'].post(urls['orders'], {
            'form': 'status', 'order_id': inline_advance.pk,
            f'status-{inline_advance.pk}-status': 'preparing', 'back': '',
        })
        inline_advance.refresh_from_db()
        check('kitchen inline dropdown can advance to preparing',
              r.status_code == 302 and inline_advance.status == 'preparing',
              f'{r.status_code}/{inline_advance.status}')

        # 5c. Inline courier assignment stays behind delivery.manage.
        courier = Courier.objects.create(
            store=store, name=f'پیک نقش {uuid4().hex[:6]}',
            phone='09127111111', is_active=True,
        )
        assignable = new_cash_order(store, product, f'roles-assign-{uuid4().hex}')
        check('inline courier form hidden before acceptance',
              f'name="assign-{assignable.pk}-courier"'
              not in owner_client.get(urls['orders']).content.decode())
        early = owner_client.post(urls['orders'], {
            'form': 'assign', 'order_id': assignable.pk,
            f'assign-{assignable.pk}-courier': courier.pk, 'back': '',
        }, follow=True)
        check('owner cannot assign courier before acceptance',
              'تایید نشده' in early.content.decode())
        for role in ('kitchen', 'cashier', 'waiter'):
            r = clients[role].post(urls['orders'], {
                'form': 'assign', 'order_id': assignable.pk,
                f'assign-{assignable.pk}-courier': courier.pk, 'back': '',
            }, follow=True)
            assignable.refresh_from_db()
            delivery = Delivery.objects.get(order=assignable)
            check(f'{role}: inline courier assignment denied',
                  delivery.courier_id is None
                  and 'مجوز تعیین پیک' in r.content.decode(),
                  str(r.status_code))
        set_order_status(assignable, Order.Status.ACCEPTED)
        r = owner_client.post(urls['orders'], {
            'form': 'assign', 'order_id': assignable.pk,
            f'assign-{assignable.pk}-courier': courier.pk, 'back': '',
        })
        assignable.refresh_from_db()
        delivery = Delivery.objects.get(order=assignable)
        check('owner may assign a courier inline',
              r.status_code == 302 and delivery.courier_id == courier.pk
              and delivery.status == Delivery.Status.ASSIGNED,
              f'{r.status_code}/{delivery.status}')

        # 6. Owner can assign and change any job role.
        target, _ = get_user_model().objects.get_or_create(
            phone='09138100009', defaults={'is_active': True},
        )
        membership = StoreMembership.objects.create(
            store=store, user=target, role=StoreMembership.Role.STAFF,
            status=StoreMembership.Status.ACTIVE,
        )
        r = owner_client.post(
            reverse('staff_change_role', kwargs={'membership_id': membership.pk}),
            {'role': 'cashier'},
        )
        membership.refresh_from_db()
        check('owner can assign a job role',
              r.status_code == 302 and membership.role == 'cashier', membership.role)
        r = owner_client.post(
            reverse('staff_change_role', kwargs={'membership_id': membership.pk}),
            {'role': 'unknown_role'},
        )
        check('unknown roles are still rejected', r.status_code == 403)

        # 7. API endpoints use the same capability table.
        req = SimpleNamespace(user=users['kitchen'], tenant=store)
        fake_order_status = type('ManagementOrderStatusView', (), {})()
        fake_products = type('ManagementProductsView', (), {})()
        check('legacy staff cannot manage products through the API',
              not can_manage(
                  SimpleNamespace(
                      user=get_user_model().objects.get(phone='09121231234'),
                      tenant=store,
                  ),
                  view=fake_products,
              ))
        fake_reports = type('ManagementReportView', (), {})()
        check('API: kitchen may reach the restricted status endpoint',
              can_manage(req, view=fake_order_status))
        check('API: kitchen cannot manage products',
              not can_manage(req, view=fake_products))
        req.user = users['cashier']
        check('API: cashier can change order status',
              can_manage(req, view=fake_order_status))
        check('API: cashier cannot manage products',
              not can_manage(req, view=fake_products))
        check('API: cashier can read reports', can_manage(req, view=fake_reports))
        check('API: cashier is not a manager for assistant insights',
              not can_manage(req, 'manager'))
        req.user = users['courier']
        check('API: courier cannot reach management endpoints',
              not can_manage(req, view=fake_order_status))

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
