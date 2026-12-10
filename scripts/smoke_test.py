"""Phase 1 smoke test: exercise all key routes with Django's test client."""
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402
from django.utils import timezone  # noqa: E402
from apps.accounts.models import OTPChallenge, User  # noqa: E402
from apps.tenants.models import Store, StoreMembership  # noqa: E402

# Dev-only: clear stale OTP challenges so repeated smoke runs are not rate-limited.
OTPChallenge.objects.all().delete()

c = Client()
results = []

# Resolve the demo store dynamically — the seeded store is currently "cafe",
# not the legacy "cafe-test". Using the ACTIVE store keeps this suite stable.
store = Store.objects.filter(status=Store.Status.ACTIVE).first()
SLUG = store.slug if store else 'cafe'
# An OWNER membership is required for store settings / billing / staff pages.
owner_membership = (
    store.memberships.filter(
        role=StoreMembership.Role.OWNER,
        status=StoreMembership.Status.ACTIVE,
    ).first()
    if store else None
)
member_user = owner_membership.user if owner_membership else None
otp_phone = member_user.phone if member_user else '09111111111'

# Platform (/manage/) is guarded by django-admin login, not store membership.
platform_client = Client()
admin_user = User.objects.filter(is_superuser=True, is_staff=True).first()
if admin_user:
    platform_client.force_login(admin_user)


def check(label, url, expected=200, client=None):
    resp = (client or c).get(url, follow=False)
    status = resp.status_code
    ok = status == expected
    results.append((label, url, status, expected, ok))
    extra = ''
    if not ok and status in (301, 302):
        extra = f' -> {resp.headers.get("Location")}'
    print(f'{"OK " if ok else "FAIL"} {label:28} {url:32} {status}{extra}')
    return resp


# Public routes
check('landing', '/')
check('login', '/auth/')
check('register anonymous', '/register/', expected=302)
check('public menu', f'/m/{SLUG}/')

# OTP login flow (dev code is stored in session by request_otp)
otp_client = Client()
resp = otp_client.post('/auth/', {'phone': otp_phone, 'next': '/dashboard/'})
print(f'OTP request: {resp.status_code} -> {resp.headers.get("Location")}')
challenge = otp_client.session.get('otp_challenge', {})
dev_code = challenge.get('dev_code', '')
resp = otp_client.get('/auth/verify/')
check('OTP verify page', '/auth/verify/', client=otp_client)
if dev_code:
    resp = otp_client.post('/auth/verify/', {'code': dev_code})
    print(f'OTP verify:  {resp.status_code} -> {resp.headers.get("Location")}')
    check('dashboard after OTP', '/dashboard/', client=otp_client)
else:
    print('OTP verify:  skipped (no dev code in session)')

# Auth-required routes (anonymous)
check('dashboard anonymous', '/dashboard/', expected=302)
check('billing anonymous', '/billing/', expected=302)
check('platform anonymous', '/manage/', expected=302)

# Authenticated store member (owner of the active store)
user = member_user or User.objects.filter(is_superuser=True).first()
c.force_login(user)
session = c.session
session['current_store'] = store.pk
session.save()

check('dashboard', '/dashboard/')
check('register authenticated', '/register/')
check('billing', '/billing/')
check('platform home', '/manage/', client=platform_client)

# Dashboard sub-pages
for label, url in [
    ('store profile', reverse('store_settings')),
    ('staff list', reverse('staff_list')),
    ('categories', reverse('category_list')),
    ('products', reverse('product_list')),
    ('tables', reverse('table_list')),
    ('theme', reverse('theme_editor')),
    ('plan list', reverse('billing_overview')),
]:
    try:
        check(label, url)
    except Exception as exc:
        print(f'ERROR {label:28} {url:32} {type(exc).__name__}: {exc}')
        results.append((label, url, 'ERROR', 200, False))

# Platform sub-pages
for label, url in [
    ('platform stores', reverse('platform_stores')),
    ('platform plans', reverse('platform_plans')),
    ('platform domains', reverse('platform_domains')),
    ('platform transactions', reverse('platform_transactions')),
]:
    try:
        check(label, url, client=platform_client)
    except Exception as exc:
        print(f'ERROR {label:28} {url:32} {type(exc).__name__}: {exc}')
        results.append((label, url, 'ERROR', 200, False))

# Detail / form pages that need an object id
from apps.catalog.models import Category, Product  # noqa: E402
from apps.subscriptions.models import SubscriptionPlan  # noqa: E402
from apps.tenants.models import StoreDomain  # noqa: E402

cat = Category.objects.filter(store=store).first()
product = Product.objects.filter(store=store).first()
paid_plan = SubscriptionPlan.objects.filter(is_trial=False, is_active=True).first()
extra_pages = [
    ('category edit', f'/dashboard/menu/categories/{cat.pk}/edit/' if cat else None),
    ('product new', '/dashboard/menu/products/new/'),
    ('product edit', f'/dashboard/menu/products/{product.pk}/edit/' if product else None),
    ('modifiers', reverse('modifier_list')),
    ('QR print', reverse('qr_print')),
    ('invoice detail', f'/billing/invoice/{store.invoices.first().pk}/' if store.invoices.exists() else None),
    ('store detail', f'/manage/stores/{store.pk}/'),
    ('plan edit', f'/manage/plans/{paid_plan.pk}/' if paid_plan else None),
    ('plan new', reverse('platform_plan_new')),
]
for label, url in extra_pages:
    if url:
        try:
            check(label, url, client=platform_client if url.startswith('/manage/') else None)
        except Exception as exc:
            print(f'ERROR {label:28} {url:32} {type(exc).__name__}: {exc}')
            results.append((label, url, 'ERROR', 200, False))

# Tenant host + public API. The demo slug "cafe" is reserved, so a verified
# custom domain is used to exercise tenant resolution (same path as production).
smoke_domain = f'menusazi-smoke-{SLUG}.test'
StoreDomain.objects.get_or_create(
    domain=smoke_domain,
    defaults={
        'store': store,
        'verified_at': timezone.now(),
        'verification_token': uuid.uuid4().hex,
        'is_primary': True,
    },
)
if smoke_domain not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append(smoke_domain)  # in-process only
sub_client = Client(HTTP_HOST=smoke_domain)
check('tenant custom-domain menu', '/', client=sub_client)
for label, url in [
    ('API store', '/api/v1/store/'),
    ('API categories', '/api/v1/catalog/categories/'),
    ('API products', '/api/v1/catalog/products/'),
    ('API theme', '/api/v1/store/theme/'),
]:
    check(label, url, client=sub_client)

failed = [r for r in results if not r[4]]
print(f'\n{len(results) - len(failed)}/{len(results)} checks passed.')
if failed:
    sys.exit(1)
