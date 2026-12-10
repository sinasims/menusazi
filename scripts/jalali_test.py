"""Jalali date input/display coverage (rolled back at the end)."""
import os
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.core.jalali import format_jalali, parse_jalali_date  # noqa: E402
from apps.core.templatetags.fa_extras import jalali  # noqa: E402
from apps.discounts.forms import CouponForm  # noqa: E402
from apps.loyalty.forms import CampaignForm  # noqa: E402
from apps.orders.forms import ReservationForm  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        owner = store.memberships.filter(role='owner').select_related('user').first().user

        check('parse Jalali date', parse_jalali_date('1405/09/09') == date(2026, 11, 30))
        check('parse Persian digits', parse_jalali_date('۱۴۰۵/۰۹/۰۹') == date(2026, 11, 30))
        check('parse ISO date compatibility', parse_jalali_date('2026-11-30') == date(2026, 11, 30))
        check('reject invalid Jalali', parse_jalali_date('1405/13/40') is None)
        check('format Gregorian to Jalali', format_jalali(date(2026, 11, 30)) == '۱۴۰۵/۰۹/۰۹')
        check('jalali filter formats ISO', jalali('2026-11-30') == '۱۴۰۵/۰۹/۰۹')

        aware = timezone.make_aware(datetime(2026, 11, 30, 14, 30))
        coupon_form = CouponForm(data={
            'code': 'JALALI20', 'kind': 'percent', 'value': 20,
            'min_order': 0, 'max_discount': '', 'starts_at': '۱۴۰۵/۰۹/۰۹',
            'starts_at_time': '14:30', 'ends_at': '', 'ends_at_time': '',
            'usage_limit': '', 'per_customer_limit': 1,
            'product': '', 'category': '', 'is_active': 'on',
        }, store=store)
        check('coupon form accepts Jalali datetime', coupon_form.is_valid(),
              coupon_form.errors.as_json() if not coupon_form.is_valid() else '')
        if coupon_form.is_valid():
            check('coupon form stores Gregorian aware datetime',
                  coupon_form.cleaned_data['starts_at'] == aware)

        campaign_form = CampaignForm(data={
            'name': 'کمپین تست شمسی', 'message': 'سلام', 'coupon_code': '',
            'inactive_days': 30, 'starts_at': '۱۴۰۵/۰۹/۰۹', 'starts_at_time': '09:00',
            'ends_at': '۱۴۰۵/۰۹/۱۰', 'ends_at_time': '10:00',
            'budget_sms': 0, 'status': 'draft',
        })
        check('campaign form accepts Jalali range', campaign_form.is_valid(),
              campaign_form.errors.as_json() if not campaign_form.is_valid() else '')

        res_form = ReservationForm(data={
            'table': '', 'customer_name': 'تست شمسی', 'phone': '09120000000',
            'reserve_date': '۱۴۰۵/۰۹/۰۹', 'reserve_time': '19:30',
            'party_size': 2, 'note': '',
        })
        check('reservation form accepts Jalali date', res_form.is_valid(),
              res_form.errors.as_json() if not res_form.is_valid() else '')

        client = Client()
        client.force_login(owner)
        analytics = client.get('/dashboard/analytics/?days=7')
        body = analytics.content.decode()
        check('analytics renders Jalali chart title', analytics.status_code == 200 and '۱۴۰۵/' in body)

        reservations = client.get('/dashboard/orders/reservations/')
        check('reservations page renders', reservations.status_code == 200)

        raise Rollback()


if __name__ == '__main__':
    try:
        with override_settings(DEBUG=False):
            main()
    except Rollback:
        pass
    passed = sum(results)
    failed = len(results) - passed
    print(f'{passed}/{passed + failed} checks passed. (All changes rolled back.)')
    sys.exit(1 if failed else 0)
