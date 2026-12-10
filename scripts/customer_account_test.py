"""Customer account of the public menu (OTP session, per-store history).

Everything runs inside one transaction and is rolled back; the cache is
cleared before/after so OTP rate-limit counters cannot leak into the other
suites. Covered: the new ``customer`` OTP purpose, isolation from the staff
login (session keys + codes), session key rotation, per-store entries and
names, normalised order history, the read-only loyalty profile, the
same-menu-only redirect rule and the fact that no dashboard session exists.
"""
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from apps.accounts.models import OTPChallenge  # noqa: E402
from apps.accounts.services import OTPError, verify_otp  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.loyalty.models import CustomerProfile  # noqa: E402
from apps.orders.models import CustomerAddress  # noqa: E402
from apps.orders.services import create_order  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


def key():
    return f'acc-{uuid.uuid4().hex}'


def sign_in(client, slug, phone, next_url=''):
    """POST the OTP flow for ``phone``; returns the verify response."""
    # Clear rate limit cache for this phone/IP to avoid test flakiness
    cache.delete_many([
        f'ratelimit:otp_request:127.0.0.1',
        f'ratelimit:otp_request:phone:{phone}',
        f'ratelimit:otp_verify:127.0.0.1',
    ])
    data = {'phone': phone}
    if next_url:
        data['next'] = next_url
    response = client.post(f'/m/{slug}/login/', data)
    if response.status_code != 302:
        return response
    code = (client.session.get('otp_challenge_customer') or {}).get('dev_code') or ''
    data = {'code': code}
    if next_url:
        data['next'] = next_url
    return client.post(f'/m/{slug}/verify/', data)


def main():
    cache.clear()
    store = Store.objects.get(slug='cafe')
    product = Product.objects.filter(store=store, is_published=True).first()

    phone_a = '09137000011'   # main customer of ``cafe``
    phone_b = '09137000022'   # same number in two menus, two names
    phone_c = '09137000033'   # open-redirect guard (bad ``next``)
    phone_d = '09137000044'   # open-redirect guard (good ``next``)
    phone_emp = '09137000055' # staff OTP sharing the session with a customer

    with transaction.atomic():
        # The seed stock must live INSIDE this transaction: the block always
        # ends with Rollback(), so anything set outside it would leak into the
        # real database (it used to leave espresso at 500 forever).
        product.stock = 500
        product.save(update_fields=['stock'])

        # ------------------------------------------------------------------ #
        # 1. The new OTP purpose exists next to the staff one.
        # ------------------------------------------------------------------ #
        check('customer OTP purpose is "customer"',
              OTPChallenge.Purpose.CUSTOMER == 'customer',
              str(OTPChallenge.Purpose.CUSTOMER))
        check('customer purpose registered in choices',
              ('customer', 'ورود مشتری') in list(OTPChallenge.Purpose.choices))

        # ------------------------------------------------------------------ #
        # 2. Sign-in: separate session key, then a rotated session id.
        # ------------------------------------------------------------------ #
        client = Client()
        page = client.get(f'/m/{store.slug}/login/')
        html = page.content.decode()
        check('login page renders', page.status_code == 200, str(page.status_code))
        check('login form posts to this menu',
              '<form method="post">' in html and store.name in html)

        response = client.post(f'/m/{store.slug}/login/', {'phone': phone_a})
        check('OTP request redirects to verify',
              response.status_code == 302 and response.url.endswith('/verify/'),
              getattr(response, 'url', str(response.status_code)))
        session = client.session
        challenge = session.get('otp_challenge_customer') or {}
        check('challenge stored under the customer key', bool(challenge))
        check('staff key stays untouched', 'otp_challenge' not in session)
        check('challenge purpose is customer',
              challenge.get('purpose') == 'customer', str(challenge.get('purpose')))
        check('challenge bound to this store', challenge.get('store') == store.pk)
        check('dev code exposed in development', bool(challenge.get('dev_code')))
        check('no staff OTP row for this phone',
              not OTPChallenge.objects.filter(phone=phone_a, purpose='login').exists())
        check('customer OTP row exists',
              OTPChallenge.objects.filter(phone=phone_a, purpose='customer').exists())

        wrong = '000000' if challenge.get('dev_code') != '000000' else '111111'
        response = client.post(f'/m/{store.slug}/verify/', {'code': wrong})
        check('wrong code stays on the verify page',
              response.status_code == 200, str(response.status_code))
        check('wrong code does not sign anyone in',
              str(store.pk) not in (client.session.get('customers') or {}))

        key_before = client.session.session_key
        response = client.post(
            f'/m/{store.slug}/verify/', {'code': challenge.get('dev_code') or ''}
        )
        check('correct code redirects to the menu',
              response.status_code == 302 and response.url == f'/m/{store.slug}/',
              getattr(response, 'url', str(response.status_code)))
        check('session id rotates after verify',
              client.session.session_key != key_before,
              f'{key_before} -> {client.session.session_key}')
        session = client.session
        customers = session.get('customers') or {}
        entry = customers.get(str(store.pk)) or {}
        check('customer entry stored for this store', entry.get('phone') == phone_a,
              str(entry))
        check('entry carries a sign-in timestamp', bool(entry.get('at')))
        check('pending customer challenge cleared',
              session.get('otp_challenge_customer') is None)
        check('no authenticated user in the session', '_auth_user_id' not in session)

        # ------------------------------------------------------------------ #
        # 3. A menu customer never reaches the dashboard.
        # ------------------------------------------------------------------ #
        response = client.get('/dashboard/')
        check('dashboard stays closed',
              response.status_code == 302 and response.url.startswith('/auth/'),
              f'{response.status_code} {getattr(response, "url", "")}')
        check('signed-in login page redirects to the account',
              client.get(f'/m/{store.slug}/login/').status_code == 302)

        page = client.get(f'/m/{store.slug}/')
        html = page.content.decode()
        check('menu links to the account', f'/m/{store.slug}/account/' in html)
        check('checkout phone prefilled', f'value="{phone_a}"' in html)

        # ------------------------------------------------------------------ #
        # 4. History: matching happens after normalisation, per store only.
        # ------------------------------------------------------------------ #
        order_one, created = create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='pickup', payment_method='counter',
            customer_name='مشتری سفارش', phone=phone_a, idempotency_key=key(),
        )
        check('first order created', created)
        order_two, created = create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 2}],
            order_type='pickup', payment_method='counter',
            customer_name='مشتری سفارش', phone='0913 700 0011',
            idempotency_key=key(),
        )
        check('order with a spaced phone created', created)
        order_three, created = create_order(
            store,
            items=[{'product_id': product.pk, 'quantity': 1}],
            order_type='pickup', payment_method='counter',
            customer_name='مشتری دیگر', phone=phone_b, idempotency_key=key(),
        )
        check('other-customer order created', created)

        page = client.get(f'/m/{store.slug}/account/')
        html = page.content.decode()
        check('account page renders', page.status_code == 200, str(page.status_code))
        check('history includes both matching orders (raw + spaced)',
              f'#{order_one.order_no}</p>' in html and f'#{order_two.order_no}</p>' in html,
              f'{order_one.order_no} / {order_two.order_no}')
        check('history excludes the other phone',
              f'#{order_three.order_no}</p>' not in html, order_three.order_no)
        check('name falls back to the latest matching order',
              'مشتری سفارش</h1>' in html)
        check('account shows no loyalty profile yet', 'سطح مشتری' not in html)

        # ------------------------------------------------------------------ #
        # 5. Read-only loyalty profile wins the name and shows the balance.
        # ------------------------------------------------------------------ #
        profile, _created = CustomerProfile.objects.get_or_create(
            store=store, phone=phone_a, defaults={'name': ''},
        )
        profile.name = 'نام پروفایل'
        profile.points = 1250
        profile.save(update_fields=['name', 'points'])

        page = client.get(f'/m/{store.slug}/account/')
        html = page.content.decode()
        check('profile name wins over the order name',
              'نام پروفایل</h1>' in html)
        check('profile balance rendered read-only',
              '۱۲۵۰' in html and 'برنزی' in html)
        check('session name refreshed from the profile',
              (client.session.get('customers') or {}).get(str(store.pk), {}).get('name')
              == 'نام پروفایل')
        check('history still limited to this phone',
              f'#{order_one.order_no}</p>' in html
              and f'#{order_two.order_no}</p>' in html
              and f'#{order_three.order_no}</p>' not in html)

        page = client.get(f'/m/{store.slug}/')
        html = page.content.decode()
        check('checkout name prefilled from the profile',
              'value="نام پروفایل"' in html)
        check('reserve name prefilled from the profile',
              'id="reserve-name"' not in html or 'value="نام پروفایل"' in html)
        check('checkout phone still prefilled', f'value="{phone_a}"' in html)

        # ------------------------------------------------------------------ #
        # 6. Staff OTP and customer OTP never mix in one session.
        # ------------------------------------------------------------------ #
        staff_client = Client()
        response = staff_client.post('/auth/', {'phone': phone_emp})
        check('staff OTP request accepted',
              response.status_code == 302, str(response.status_code))
        session = staff_client.session
        staff_challenge = session.get('otp_challenge') or {}
        check('staff challenge uses its own key',
              bool(staff_challenge) and session.get('otp_challenge_customer') is None)

        response = staff_client.post(f'/m/{store.slug}/login/', {'phone': phone_emp})
        check('customer OTP request accepted',
              response.status_code == 302, str(response.status_code))
        session = staff_client.session
        customer_challenge = session.get('otp_challenge_customer') or {}
        check('customer login keeps the staff challenge',
              bool(customer_challenge) and session.get('otp_challenge') is not None)
        check('challenges carry different purposes',
              staff_challenge.get('purpose') == 'login'
              and customer_challenge.get('purpose') == 'customer',
              f"{staff_challenge.get('purpose')} / {customer_challenge.get('purpose')}")

        staff_code = staff_challenge.get('dev_code') or ''
        customer_code = customer_challenge.get('dev_code') or ''
        # A rare code collision would make the cross-checks meaningless.
        for _ in range(2):
            if staff_code and customer_code and staff_code != customer_code:
                break
            # Clear rate limit cache for staff login
            cache.delete_many([
                f'ratelimit:otp_request:127.0.0.1',
                f'ratelimit:otp_request:phone:{phone_emp}',
                f'ratelimit:otp_verify:127.0.0.1',
            ])
            staff_client.post(f'/m/{store.slug}/login/', {'phone': phone_emp})
            customer_code = (
                staff_client.session.get('otp_challenge_customer') or {}
            ).get('dev_code') or ''
        check('staff and customer codes are different',
              bool(customer_code) and staff_code != customer_code,
              f'{staff_code} vs {customer_code}')

        try:
            verify_otp(phone_emp, customer_code, 'login', ip='127.0.0.1')
            staff_consumed = True
        except OTPError:
            staff_consumed = False
        check('customer code cannot open the staff session', not staff_consumed)

        response = staff_client.post(f'/m/{store.slug}/verify/', {'code': staff_code})
        check('staff code rejected on the customer page',
              response.status_code == 200, str(response.status_code))
        response = staff_client.post(f'/m/{store.slug}/verify/', {'code': customer_code})
        check('customer code signs in',
              response.status_code == 302, str(response.status_code))
        session = staff_client.session
        check('staff challenge survives the customer sign-in',
              session.get('otp_challenge') is not None)
        check('staff user still not logged in', '_auth_user_id' not in session)

        # The staff flow must not wipe the customer entries of a session.
        # Clear rate limit cache for staff login page
        cache.delete_many([
            f'ratelimit:login_page:127.0.0.1',
            f'ratelimit:otp_request:127.0.0.1',
            f'ratelimit:otp_request:phone:09137000066',
            f'ratelimit:otp_verify:127.0.0.1',
        ])
        response = client.post('/auth/', {'phone': '09137000066'})
        session = client.session
        customers = session.get('customers') or {}
        check('staff OTP request keeps customer entries',
              str(store.pk) in customers and session.get('otp_challenge') is not None,
              str(sorted(customers)))

        # ------------------------------------------------------------------ #
        # 7. Redirects only ever stay inside this menu.
        # ------------------------------------------------------------------ #
        bad_next = Client()
        response = sign_in(bad_next, store.slug, phone_c, next_url='/dashboard/')
        check('external next falls back to the menu',
              response.status_code == 302 and response.url == f'/m/{store.slug}/',
              getattr(response, 'url', str(response.status_code)))

        good_next = Client()
        target = f'/m/{store.slug}/?table=abc'
        response = sign_in(good_next, store.slug, phone_d, next_url=target)
        check('same-menu next is honoured',
              response.status_code == 302 and response.url == target,
              getattr(response, 'url', str(response.status_code)))

        # ------------------------------------------------------------------ #
        # 8. One session, two menus: separate entries, separate names.
        # ------------------------------------------------------------------ #
        other = Store.objects.create(
            slug=f'acc{uuid.uuid4().hex[:8]}', name='فروشگاه تست حساب',
            phone='02111122334',
        )
        CustomerProfile.objects.create(store=store, phone=phone_b, name='نام کافه')
        CustomerProfile.objects.create(store=other, phone=phone_b, name='نام دیگر')

        signed_out = Client()
        response = signed_out.get(f'/m/{store.slug}/account/')
        check('signed-out account redirects to login',
              response.status_code == 302 and response.url.endswith('/login/'),
              getattr(response, 'url', str(response.status_code)))
        html = signed_out.get(f'/m/{store.slug}/').content.decode()
        check('signed-out menu links to login', f'/m/{store.slug}/login/' in html)
        check('signed-out menu leaks no phone', f'value="{phone_a}"' not in html)

        pair = Client()
        response = sign_in(pair, other.slug, phone_b)
        check('second menu sign-in works',
              response.status_code == 302, str(response.status_code))
        response = sign_in(pair, store.slug, phone_b)
        check('same phone signs in to the first menu too',
              response.status_code == 302, str(response.status_code))
        session = pair.session
        customers = session.get('customers') or {}
        check('both menus keep their own entry',
              str(store.pk) in customers and str(other.pk) in customers
              and customers[str(store.pk)].get('phone') == phone_b
              and customers[str(other.pk)].get('phone') == phone_b,
              str(sorted(customers)))
        check('each menu keeps its own name',
              customers[str(store.pk)].get('name') == 'نام کافه'
              and customers[str(other.pk)].get('name') == 'نام دیگر',
              str({k: v.get('name') for k, v in customers.items()}))

        html = pair.get(f'/m/{store.slug}/account/').content.decode()
        check('first menu shows only its own name',
              'نام کافه' in html and 'نام دیگر' not in html)
        html = pair.get(f'/m/{other.slug}/account/').content.decode()
        check('second menu shows only its own name',
              'نام دیگر' in html and 'نام کافه' not in html)

        response = pair.post(f'/m/{store.slug}/logout/')
        check('logout redirects to the menu',
              response.status_code == 302 and response.url == f'/m/{store.slug}/',
              getattr(response, 'url', str(response.status_code)))
        customers = pair.session.get('customers') or {}
        check('logout clears only this menu',
              str(store.pk) not in customers and str(other.pk) in customers,
              str(sorted(customers)))
        check('signed-out account needs the login again',
              pair.get(f'/m/{store.slug}/account/').status_code == 302)

        # ------------------------------------------------------------------ #
        # 9. Saved delivery addresses + history filter/sorting markup.       #
        # ------------------------------------------------------------------ #
        address = CustomerAddress.objects.create(
            store=store, phone=phone_a, label='خانه', address='خیابان خیالی ۱۲',
        )
        page = client.get(f'/m/{store.slug}/account/')
        html = page.content.decode()
        check('account renders the saved-address list',
              'خیابان خیالی ۱۲' in html and 'آدرس‌های من' in html)
        check('account renders the address add form',
              f'data-address-add="/m/{store.slug}/account/address/add/"' in html)
        check('account renders the history list container',
              'id="acc-order-list"' in html)
        check('address add opens the modal', 'data-address-open="add"' in html
              and 'id="address-modal"' in html)
        check('address modal form posts to the add endpoint',
              f'data-address-add="/m/{store.slug}/account/address/add/"' in html)
        check('history carries filter/sort data attributes',
              'data-status-raw="' in html and 'data-total-raw="' in html
              and 'data-created="' in html)
        check('history filter and sort controls render',
              'id="acc-order-filter"' in html and 'id="acc-order-sort"' in html)

        response = client.post(f'/m/{store.slug}/account/address/add/', data={
            'label': 'محل کار', 'address': 'پاسدار ۷، بلوک فلزیک',
        })
        check('address add redirects back to the account',
              response.status_code == 302 and response.url.endswith('/account/'),
              getattr(response, 'url', str(response.status_code)))
        check('address added for the signed-in customer',
              CustomerAddress.objects.filter(
                  store=store, phone=phone_a, address='پاسدار ۷، بلوک فلزیک').exists())

        client.post(f'/m/{store.slug}/account/address/{address.pk}/default/')
        address.refresh_from_db()
        check('address set as default', address.is_default)
        check('address rows expose the edit modal trigger',
              f'data-address-pk="{address.pk}"' in html
              and 'data-address-open="edit"' in html)
        response = client.post(f'/m/{store.slug}/account/address/{address.pk}/delete/')
        check('address delete redirects back to the account',
              response.status_code == 302, getattr(response, 'url', ''))
        check('address deleted', not CustomerAddress.objects.filter(pk=address.pk).exists())
        CustomerAddress.objects.filter(store=store, phone=phone_a).delete()

        page = client.get(f'/m/{store.slug}/')
        html = page.content.decode()
        check('menu offers saved addresses to the signed-in customer',
              'id="saved-address"' not in html)  # the list was cleaned above
        CustomerAddress.objects.create(
            store=store, phone=phone_a, label='خانه', address='خیابان خیالی ۱۲',
        )
        page = client.get(f'/m/{store.slug}/')
        html = page.content.decode()
        check('menu offers saved addresses to the signed-in customer',
              'id="saved-address"' in html and 'خیابان خیالی ۱۲' in html)
        check('saved address picker has a “new address” fallback',
              'value="new"' in html)
        html = signed_out.get(f'/m/{store.slug}/').content.decode()
        check('menu has no saved-address picker for guests',
              'id="saved-address"' not in html)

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
