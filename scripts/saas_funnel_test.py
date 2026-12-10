"""Verify the SaaS purchase funnel end-to-end without external side effects.

Covers: landing plan CTA -> login/register -> billing -> ZarinPal checkout ->
callback activation. SMS stays in console mode and the gateway is mocked; every
database write happens inside a transaction that is rolled back at the end, so
the demo cafe is left untouched.
"""
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.subscriptions.models import (  # noqa: E402
    PaymentAttempt,
    Subscription,
    SubscriptionInvoice,
    SubscriptionPlan,
)
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    extra = f'  [{detail}]' if detail else ''
    print(f'{"OK " if ok else "FAIL"} {label:48}{extra}')
    return ok


class Rollback(Exception):
    """Used to unwind the outer atomic block after all checks."""


class FakeGateway:
    """Minimal stand-in for ZarinPalClient (no network)."""

    authority = 'STESTSAASFUNNEL00000000000000001'

    def request_payment(self, **kwargs):
        return {'authority': self.authority, 'code': 100, 'fee': 0}

    def start_url(self, authority):
        return f'https://sandbox.zarinpal.com/pg/StartPay/{authority}'

    def verify(self, **kwargs):
        return {
            'code': 100, 'ok': True, 'ref_id': '9988776655',
            'card_pan': '', 'message': '', 'raw': {'code': 100, 'ref_id': '9988776655'},
        }


def main():
    with transaction.atomic():
        plan = SubscriptionPlan.objects.get(slug='3month')
        select_url = f'/billing/select/{plan.slug}/'
        billing_url = f'/billing/?plan={plan.slug}'

        # ---------------------------------------------------------------- #
        # 1. The old broken redirect now lands on a real login page.
        # ---------------------------------------------------------------- #
        anonymous = Client()
        for path in ('/register/', '/billing/'):
            response = anonymous.get(path, follow=True)
            check(
                f'anonymous {path} ends on login page',
                response.status_code == 200
                and response.request['PATH_INFO'] in ('/auth/', '/auth/login/'),
                f'{response.status_code} {response.request["PATH_INFO"]}',
            )

        landing = anonymous.get('/').content.decode('utf-8')
        check('landing paid plan links to select_plan', select_url in landing)
        check('landing trial CTA still uses register', '/register/' in landing)
        check('anonymous landing shows login button', '>ورود</a>' in landing)
        check('anonymous landing has no logout form', 'action="/auth/logout/"' not in landing)

        response = anonymous.get(select_url, follow=True)
        chain = response.redirect_chain
        check(
            'anonymous plan CTA → login with next',
            response.status_code == 200
            and len(chain) >= 1
            and f'next={select_url}' in chain[0][0],
            str(chain[:1]),
        )

        # ---------------------------------------------------------------- #
        # 2. Existing owner: OTP login → selected plan → billing page.
        # ---------------------------------------------------------------- #
        owner = User.objects.get(phone='09111517705')
        client = Client()
        client.post('/auth/', {'phone': owner.phone, 'next': select_url})
        dev_code = (client.session.get('otp_challenge') or {}).get('dev_code', '')
        check('console OTP code available', bool(dev_code))
        response = client.post('/auth/verify/', {'code': dev_code})
        check(
            'OTP verify returns to plan selection',
            response.status_code == 302 and response.headers.get('Location') == select_url,
            response.headers.get('Location', ''),
        )
        authed_landing = client.get('/').content.decode('utf-8')
        check('logged-in landing shows dashboard button', '>داشبورد کافه</a>' in authed_landing)
        check('logged-in landing shows logout form', 'action="/auth/logout/"' in authed_landing)
        check(
            'logged-in landing hides login buttons',
            '>ورود</a>' not in authed_landing and '>ورود به پنل</a>' not in authed_landing,
        )
        response = client.get(select_url)
        check(
            'owner → billing with chosen plan',
            response.status_code == 302 and response.headers.get('Location') == billing_url,
            response.headers.get('Location', ''),
        )
        response = client.get(billing_url)
        content = response.content.decode('utf-8')
        check('billing page renders', response.status_code == 200)
        check('chosen plan is highlighted', 'پلن انتخابی شما' in content)

        # ---------------------------------------------------------------- #
        # 3. Brand-new owner: plan choice survives registration.
        # ---------------------------------------------------------------- #
        new_user = User.objects.create(phone='09120000009', first_name='جدید')
        new_client = Client()
        new_client.force_login(new_user)
        response = new_client.get(select_url)
        check(
            'new user → register with next',
            response.status_code == 302
            and response.headers.get('Location') == f'/register/?next={select_url}',
            response.headers.get('Location', ''),
        )
        response = new_client.post('/register/', {
            'name': 'کافه مسیر خرید',
            'slug': 'funneltest',
            'business_type': 'cafe',
            'phone': '09120000009',
            'city': 'تهران',
            'address': '',
            'email': '',
            'description': '',
            'next': select_url,
        })
        check(
            'registration keeps chosen plan',
            response.status_code == 302 and response.headers.get('Location') == select_url,
            response.headers.get('Location', ''),
        )
        response = new_client.get(select_url)
        check(
            'new owner → billing with chosen plan',
            response.status_code == 302 and response.headers.get('Location') == billing_url,
            response.headers.get('Location', ''),
        )
        check('new store really created', Store.objects.filter(slug='funneltest').exists())

        # ---------------------------------------------------------------- #
        # 4. Checkout + callback (gateway mocked, no real money movement).
        # ---------------------------------------------------------------- #
        with patch('apps.subscriptions.services.ZarinPalClient', return_value=FakeGateway()):
            response = client.post('/billing/start/', {'plan_id': plan.pk})
            check(
                'checkout redirects to gateway',
                response.status_code == 302 and 'StartPay' in response.headers.get('Location', ''),
                response.headers.get('Location', ''),
            )
            attempt = PaymentAttempt.objects.order_by('-pk').first()
            check(
                'payment attempt started',
                attempt.status == 'started' and attempt.authority == FakeGateway.authority,
                f'{attempt.status} / {attempt.authority}',
            )
            response = client.get('/billing/callback/', {
                'Authority': attempt.authority, 'Status': 'OK',
            })
            check('callback page renders', response.status_code == 200)

        attempt.refresh_from_db()
        invoice = attempt.invoice
        check('attempt marked successful', attempt.status == 'success')
        check('invoice marked paid', invoice.status == 'paid')
        subscription = Subscription.objects.order_by('-pk').first()
        check(
            'subscription activated with chosen plan',
            subscription.plan_id == plan.pk and subscription.status == 'active',
            f'{subscription.plan.slug} / {subscription.status}',
        )
        expected_quota = int(plan.limit_map.get('sms_quota') or 0)
        check(
            'SMS quota snapped from plan',
            subscription.sms_quota_granted == expected_quota,
            f'{subscription.sms_quota_granted}',
        )

        subscriptions_before = Subscription.objects.count()
        with patch('apps.subscriptions.services.ZarinPalClient', return_value=FakeGateway()):
            client.get('/billing/callback/', {
                'Authority': attempt.authority, 'Status': 'OK',
            })
        check(
            'duplicate callback is idempotent',
            Subscription.objects.count() == subscriptions_before,
        )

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
