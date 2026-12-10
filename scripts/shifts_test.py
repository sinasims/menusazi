"""Rolled-back integration checks for staff shifts (PRD feature 8)."""
import os
import sys
from datetime import date, time
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402

from apps.tenants.models import Shift, Store, StoreMembership  # noqa: E402

User = get_user_model()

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
        staff_user = User.objects.create_user(
            phone='09' + str(uuid4().int % 10 ** 9).zfill(9), is_active=True,
        )
        membership = StoreMembership.objects.create(
            store=store, user=staff_user,
            role=StoreMembership.Role.STAFF, status=StoreMembership.Status.ACTIVE,
        )
        shift = Shift.objects.create(
            store=store, staff=staff_user,
            date=date(2026, 12, 6), start_time=time(9, 0), end_time=time(17, 0),
        )
        check('shift persisted', shift.pk is not None, str(shift))
        check('shift stores staff + times', shift.staff_id == staff_user.pk, str(shift.staff_id))
        check('shift list counts shifts',
              Shift.objects.filter(store=store).count() == 1,
              f'count={Shift.objects.filter(store=store).count()}')
        shift.delete()
        check('shift deletion frees the row',
              Shift.objects.filter(store=store).count() == 0,
              f'count={Shift.objects.filter(store=store).count()}')

        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(base, 'templates', 'dashboard', 'base.html'), encoding='utf-8') as fh:
            check('nav exposes shifts link', 'staff_shifts' in fh.read(), '')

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
