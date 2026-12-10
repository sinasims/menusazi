"""Verify recovery when the gateway callback never reaches our site.

Simulates: paid successfully, internet dropped on return, no callback. All
providers are mocked and every database write is rolled back at the end.
"""
import os
import sys
import uuid
from datetime import timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.orders.models import Order, OrderPayment  # noqa: E402
from apps.orders.tasks import (  # noqa: E402
    recheck_stale_payments,
    release_expired_unpaid_orders,
)
from apps.subscriptions.models import (  # noqa: E402
    PaymentAttempt,
    Subscription,
    SubscriptionPlan,
)
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    extra = f'  [{detail}]' if detail else ''
    print(f'{"OK " if ok else "FAIL"} {label:52}{extra}')


class Rollback(Exception):
    """Unwinds the outer atomic block after the checks."""


class NetworkDown(Exception):
    pass


class FakeGateway:
    authority = 'STESTRECOVERY0000000000000000001'
    request_calls = 0
    network_down = False
    paid = True

    def __init__(self, *args, **kwargs):
        # Accept the real client's ``store`` argument; flags stay class-level.
        pass

    def request_payment(self, **kwargs):
        type(self).request_calls += 1
        return {'authority': self.authority, 'code': 100, 'fee': 0}

    def start_url(self, authority):
        return f'https://sandbox.zarinpal.com/pg/StartPay/{authority}'

    def verify(self, **kwargs):
        if self.network_down:
            raise NetworkDown('ارتباط با درگاه قطع شد')
        if self.paid:
            return {
                'ok': True, 'code': 100, 'ref_id': '7766554433',
                'raw': {'code': 100, 'ref_id': '7766554433'},
            }
        return {'ok': False, 'code': -1, 'message': 'پرداخت نشده', 'raw': {'code': -1}}


def make_order(store, total=67000):
    unique = uuid.uuid4().hex[:12].upper()
    order = Order.objects.create(
        store=store,
        order_no=unique,
        idempotency_key=f'recovery-{unique}',
        order_type=Order.OrderType.PICKUP,
        customer_name='مشتری بازیابی',
        phone='09111517705',
        items_amount=total,
        total_amount=total,
        payment_method=Order.PaymentMethod.ONLINE,
        payment_status=Order.PaymentStatus.UNPAID,
        status=Order.Status.PENDING_PAYMENT,
    )
    OrderPayment.objects.create(
        order=order, authority=FakeGateway.authority, amount=total,
        status=OrderPayment.Status.PENDING,
    )
    return order


def age(order, minutes):
    Order.objects.filter(pk=order.pk).update(
        created_at=timezone.now() - timedelta(minutes=minutes),
    )
    OrderPayment.objects.filter(order=order).update(
        created_at=timezone.now() - timedelta(minutes=minutes),
    )


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        owner = User.objects.get(phone='09111517705')
        plan = SubscriptionPlan.objects.get(slug='3month')
        anonymous = Client()

        # ---------------------------------------------------------------- #
        # 1. Callback lost: recheck by the saved authority recovers payment.
        # ---------------------------------------------------------------- #
        order = make_order(store)
        recheck_url = f'/m/{store.slug}/order/{order.token}/pay/recheck/'
        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            response = anonymous.post(recheck_url)
        check('order recheck redirects with paid=1',
              response.status_code == 302 and 'paid=1' in response.headers.get('Location', ''),
              response.headers.get('Location', ''))
        order.refresh_from_db()
        check('order marked paid and auto-accepted after recheck',
              order.payment_status == Order.PaymentStatus.PAID
              and order.status == Order.Status.ACCEPTED
              and order.accepted_at is not None)
        check('order payment verified',
              order.payment.status == OrderPayment.Status.VERIFIED)

        # A second recheck must not apply anything twice.
        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            anonymous.post(recheck_url)
        check('order recheck is idempotent',
              Subscription.objects.filter(store=store).count() == 1)

        # ---------------------------------------------------------------- #
        # 2. Network error during callback → UNKNOWN, recoverable later.
        # ---------------------------------------------------------------- #
        order2 = make_order(store, total=45000)
        bad_gateway = type('BadGateway', (FakeGateway,), {'network_down': True})
        callback_url = f'/m/{store.slug}/pay/{order2.token}/'
        with patch('apps.orders.services.StoreZarinPalClient', bad_gateway):
            anonymous.get(callback_url, {'Authority': FakeGateway.authority, 'Status': 'OK'})
        order2.payment.refresh_from_db()
        check('network error keeps payment UNKNOWN',
              order2.payment.status == OrderPayment.Status.UNKNOWN,
              order2.payment.status)

        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            response = anonymous.post(
                f'/m/{store.slug}/order/{order2.token}/pay/recheck/'
            )
        order2.refresh_from_db()
        check('unknown payment recovered on recheck',
              response.status_code == 302 and order2.payment_status == Order.PaymentStatus.PAID)

        # ---------------------------------------------------------------- #
        # 3. "Try again" must reuse the existing authority, never a new one.
        # ---------------------------------------------------------------- #
        order3 = make_order(store, total=55000)
        FakeGateway.request_calls = 0
        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            response = anonymous.post(
                f'/m/{store.slug}/order/{order3.token}/pay/start/'
            )
        payload = response.json() if response.status_code == 200 else {}
        check('retry reuses saved authority',
              response.status_code == 200
              and payload.get('ok') is True
              and FakeGateway.authority in payload.get('redirect_url', '')
              and FakeGateway.request_calls == 0,
              f'request_payment calls = {FakeGateway.request_calls}, body = {payload}')

        # ---------------------------------------------------------------- #
        # 4. Subscription: lost callback → manual recheck activates plan.
        # ---------------------------------------------------------------- #
        client = Client()
        client.force_login(owner)
        subs_before = Subscription.objects.filter(store=store).count()
        with patch('apps.subscriptions.services.ZarinPalClient', FakeGateway):
            client.post('/billing/start/', {'plan_id': plan.pk})
        attempt = PaymentAttempt.objects.order_by('-pk').first()
        check('subscription attempt has authority', bool(attempt.authority))
        with patch('apps.subscriptions.services.ZarinPalClient', FakeGateway):
            response = client.post(f'/billing/attempt/{attempt.pk}/recheck/')
        check('subscription recheck redirects to billing',
              response.status_code == 302
              and (
                  response.headers.get('Location', '').startswith('/billing/')
                  or response.headers.get('Location', '').startswith('/dashboard/billing/')
              ),
              f'{response.status_code} {response.headers.get("Location", "")}')
        check('subscription activated after recheck',
              Subscription.objects.filter(store=store).count() == subs_before + 1)
        new_sub = Subscription.objects.order_by('-pk').first()
        check('quota snapped on recovered subscription',
              new_sub.sms_quota_granted == int(plan.limit_map.get('sms_quota') or 0))

        # ---------------------------------------------------------------- #
        # 5. Celery recovery tasks (called directly — eager mode).
        # ---------------------------------------------------------------- #
        order4 = make_order(store, total=89000)
        age(order4, 5)
        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            result = recheck_stale_payments.apply().get()
        order4.refresh_from_db()
        check('periodic recheck recovers old payment',
              order4.payment_status == Order.PaymentStatus.PAID
              and result.get('recovered', 0) >= 1,
              str(result))

        # Explicit failure after 10 minutes → safe to cancel.
        order5 = make_order(store, total=12000)
        age(order5, 15)
        OrderPayment.objects.filter(order=order5).update(
            status=OrderPayment.Status.FAILED,
        )
        with patch('apps.orders.services.StoreZarinPalClient', FakeGateway):
            release_expired_unpaid_orders.apply()
        order5.refresh_from_db()
        check('confirmed unpaid order released after 10 min',
              order5.status == Order.Status.CANCELLED)

        # Uncertain answer → reservation must be kept.
        order6 = make_order(store, total=15000)
        age(order6, 15)
        with patch('apps.orders.services.StoreZarinPalClient', bad_gateway):
            release_expired_unpaid_orders.apply()
        order6.refresh_from_db()
        check('uncertain order is NOT released',
              order6.status == Order.Status.PENDING_PAYMENT)

        # ---------------------------------------------------------------- #
        # 6. Sandbox answers "not paid" with HTTP 401 + code -51: that is a
        #    DEFINITIVE negative (not a lost connection) → release it.
        # ---------------------------------------------------------------- #
        class SandboxResp:
            status_code = 401

            def json(self):
                return {
                    'data': {},
                    'errors': {
                        'message': 'Session is not valid, session is not active paid try.',
                        'code': -51, 'validations': [],
                    },
                }

        order7 = make_order(store, total=22000)
        age(order7, 15)
        with patch('apps.subscriptions.gateway.requests.post',
                   lambda *a, **k: SandboxResp()):
            release_expired_unpaid_orders.apply()
        order7.refresh_from_db()
        check('definitive -51 answer releases the order',
              order7.status == Order.Status.CANCELLED, order7.status)
        check('sandbox -51 marks the payment failed (not unknown)',
              order7.payment.status == OrderPayment.Status.FAILED,
              order7.payment.status)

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
