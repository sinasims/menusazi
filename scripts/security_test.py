"""Stage-2 security checks: rate limits, safe production settings, no secrets.

Everything runs inside one transaction and is rolled back; the cache is
cleared before/after so counters cannot leak into other scripts.
"""
import importlib
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402

from apps.api.throttling import APIRateThrottle, OTPRateThrottle  # noqa: E402
from apps.api.views import OTPRequestView, OTPVerifyView  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.core.ratelimit import RateLimitExceeded, consume  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


class SafeRateLimits:
    """Small limits for deterministic view-level checks."""


def main():
    cache.clear()
    store = Store.objects.get(slug='cafe')
    product = Product.objects.filter(store=store, is_published=True).first()

    with transaction.atomic():
        product.stock = 200
        product.save(update_fields=['stock'])

        # ---------------------------------------------------------------- #
        # 1. Cache-backed limiter is atomic and returns remaining quota.
        # ---------------------------------------------------------------- #
        with override_settings(RATE_LIMITS={'unit': (2, 60)}):
            check('limiter counts requests', consume('unit', 'same-client') == 1)
            check('limiter tracks remaining', consume('unit', 'same-client') == 0)
            try:
                consume('unit', 'same-client')
                blocked = False
            except RateLimitExceeded as exc:
                blocked = exc.retry_after > 0
            check('limiter rejects over-quota client', blocked)
            check('limiter isolates identities', consume('unit', 'other-client') == 1)

        # ---------------------------------------------------------------- #
        # 2. Web OTP request endpoint honours the shared limit.
        # ---------------------------------------------------------------- #
        cache.clear()
        with override_settings(RATE_LIMITS={
            'otp_request': (2, 60), 'otp_verify': (30, 600),
        }):
            codes = []
            for phone in ('09138111111', '09138222222', '09138333333'):
                response = Client().post('/auth/', {'phone': phone})
                codes.append(response.status_code)
            limited_page = Client().post('/auth/', {'phone': '09138444444'})
            check('first two OTP requests accepted', codes[:2] == [302, 302], str(codes))
            check('third OTP request blocked', codes[2] == 200 and 'زیادی' in limited_page.content.decode())
            check('blocked request issues no challenge',
                  limited_page.client.session.get('otp_challenge') is None)

        # ---------------------------------------------------------------- #
        # 3. Public order endpoint returns HTTP 429 beyond its quota.
        # ---------------------------------------------------------------- #
        cache.clear()
        with override_settings(RATE_LIMITS={
            'order_create': (2, 60), 'order_phone': (10, 3600),
        }):
            statuses = []
            for index in range(3):
                response = Client().post(f'/m/{store.slug}/order/', data={
                    'items': [{'product_id': product.pk, 'quantity': 1}],
                    'order_type': 'delivery',
                    'payment_method': 'cod',
                    'customer_name': 'تست امنیت',
                    'phone': '09120000000',
                    'address': 'تهران',
                    'idempotency_key': f'security-{uuid.uuid4().hex}',
                }, content_type='application/json')
                statuses.append(response.status_code)
            check('order rate limit returns 429', statuses == [200, 200, 429], str(statuses))

        # ---------------------------------------------------------------- #
        # 4. DRF throttles wired and OTP throttle keys by phone.
        # ---------------------------------------------------------------- #
        check('API default throttle configured',
              settings.REST_FRAMEWORK['DEFAULT_THROTTLE_CLASSES'] == [
                  'apps.api.throttling.APIRateThrottle',
              ])
        check('OTP views use phone + IP throttles',
              OTPRequestView.throttle_classes == [APIRateThrottle, OTPRateThrottle]
              and OTPVerifyView.throttle_classes == [APIRateThrottle, OTPRateThrottle])

        class DummyRequest:
            data = {'phone': '0912 345 678'}
            META = {'REMOTE_ADDR': '127.0.0.1'}

        OTPRateThrottle.rate = None  # force rate discovery from settings
        key_one = OTPRateThrottle().get_cache_key(DummyRequest(), None)
        DummyRequest.data = {'phone': '0912345678'}
        key_two = OTPRateThrottle().get_cache_key(DummyRequest(), None)
        check('OTP throttle normalizes phone', key_one and key_one == key_two, str(key_one))

        # ---------------------------------------------------------------- #
        # 5. Production settings are strict.
        # ---------------------------------------------------------------- #
        os.environ['SECRET_KEY'] = 'security-test-only-secret-key'
        os.environ['ALLOWED_HOSTS'] = 'example.com'
        prod = importlib.import_module('config.settings.prod')
        check('prod has no DEBUG', prod.DEBUG is False)
        check('prod requires explicit SECRET_KEY', prod.SECRET_KEY == os.environ['SECRET_KEY'])
        check('prod disables eager Celery', prod.CELERY_TASK_ALWAYS_EAGER is False)
        check('prod uses shared Redis cache',
              prod.CACHES['default']['BACKEND'].endswith('RedisCache'))
        check('prod hardens cookies',
              prod.SESSION_COOKIE_HTTPONLY and prod.SESSION_COOKIE_SECURE
              and prod.CSRF_COOKIE_HTTPONLY and prod.CSRF_COOKIE_SECURE)
        check('prod sets referrer policy', prod.SECURE_REFERRER_POLICY == 'same-origin')

        # ---------------------------------------------------------------- #
        # 6. No live credentials in the public example file.
        # ---------------------------------------------------------------- #
        example = (ROOT / '.env.example').read_text(encoding='utf-8')
        token_lines = [
            line for line in example.splitlines()
            if line.startswith('TELEGRAM_BOT_TOKEN=') and len(line.split('=', 1)[1].strip()) > 0
        ]
        check('.env.example has no bot token', not token_lines)

        raise Rollback()

    cache.clear()


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
