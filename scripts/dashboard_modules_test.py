"""Every new PRD module page must render for the right roles (rolled back)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from decimal import Decimal  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.dashboard.permissions import can  # noqa: E402
from apps.tenants.models import Store, StoreMembership  # noqa: E402
from apps.tenants.services import store_menu_url  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


class Rollback(Exception):
    pass


SHARED = [
    'delivery_board', 'delivery_zone_list', 'delivery_zone_create',
    'courier_list', 'courier_create',
    'inventory_ingredient_list', 'inventory_ingredient_create',
    'inventory_movement_create', 'inventory_report',
    'analytics_report', 'assistant_page',
    'kitchen_board',
]
MANAGER = SHARED + [
    'coupon_list', 'coupon_create', 'coupon_usages',
    'loyalty_customer_list', 'campaign_list', 'campaign_create',
]


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        owner = store.memberships.filter(role='owner').first().user
        staff_membership = store.memberships.filter(
            role__in=['owner', 'manager', 'staff'], status='active',
        ).exclude(user=owner).first()

        for label, user, names in [
            ('owner', owner, MANAGER),
            ('staff', staff_membership.user, SHARED),
        ]:
            client = Client()
            client.force_login(user)
            page = client.get('/dashboard/')
            check(f'{label}: dashboard shell renders', page.status_code == 200,
                  str(page.status_code))
            html = page.content.decode()
            for name in names:
                try:
                    url = reverse(name)
                except Exception as exc:
                    check(f'{label}: {name} reversible', False, str(exc))
                    continue
                response = client.get(url)
                check(f'{label}: {name}', response.status_code == 200,
                      str(response.status_code))

            # Staff must not see manager-only navigation entries.
            if label == 'staff':
                check('staff: no coupon nav link', 'coupon_list' not in html
                      and 'تخفیف و کوپن' not in html)

        # Detail pages with real objects.
        client = Client()
        client.force_login(owner)
        tables_html = client.get(reverse('table_list')).content.decode()
        check('tables page embeds QR images',
              '<img src="data:image/png;base64,' in tables_html)
        check('tables page does not use the menu URL as an image',
              'src="http://' not in tables_html and 'src="/?table=' not in tables_html)
        table = store.tables.first()
        if table:
            menu_url = store_menu_url(store, table_token=table.qr_token)
            check('QR target uses the local menu port',
                  ':8001/?table=' in menu_url)
            check('table name links to its menu in a safe new tab',
                  f'href="{menu_url}" target="_blank" rel="noopener noreferrer"'
                  in tables_html)
            check('QR image is wrapped in the same menu link',
                  f'<a href="{menu_url}"' in tables_html
                  and '<img src="data:image/png;base64,' in tables_html)
        product = store.products.filter(is_published=True).first()
        check('owner: recipe editor opens',
              client.get(reverse('inventory_recipe_edit', args=[product.pk])).status_code == 200)

        # Map coordinates: the menu footer links them, so the settings form
        # must expose and validate them.
        settings_url = reverse('store_settings')
        settings_html = client.get(settings_url).content.decode()
        check('store settings exposes the latitude input', 'name="latitude"' in settings_html)
        check('store settings exposes the longitude input', 'name="longitude"' in settings_html)

        payload = {
            'name': store.name,
            'business_type': store.business_type,
            'phone': store.phone,
            'email': store.email or '',
            'city': store.city or '',
            'address': store.address or '',
            'description': store.description or '',
            'latitude': '35.6892',
            'longitude': '51.3890',
        }
        client.post(settings_url, payload)
        store.refresh_from_db()
        check('store settings saves the coordinates',
              store.latitude == Decimal('35.6892') and store.longitude == Decimal('51.389'),
              f'{store.latitude},{store.longitude}')

        menu_html = Client().get(f'/m/{store.slug}/').content.decode()
        check('menu footer links the saved coordinates',
              f'https://maps.google.com/?q={store.latitude},{store.longitude}' in menu_html)

        response = client.post(settings_url, dict(payload, latitude='120'))
        store.refresh_from_db()
        check('out-of-range latitude is refused with a Farsi error',
              response.status_code == 200
              and 'بین -90 تا 90' in response.content.decode()
              and store.latitude == Decimal('35.6892'),
              str(store.latitude))

        # «پروفایل من»: every panel role edits their own public team card,
        # while the phone and the store role stay out of reach.
        profile_url = reverse('profile_edit')
        profile_html = client.get(profile_url).content.decode()
        check('profile page renders for owner', 'name="title"' in profile_html
              and 'name="bio"' in profile_html and 'name="photo"' in profile_html)
        check('profile page never exposes phone or role',
              'name="phone"' not in profile_html
              and 'name="role"' not in profile_html)
        check('profile page links the public about page',
              f'/m/{store.slug}/about/' in profile_html)

        owner_membership = store.memberships.get(user=owner)
        posted = client.post(profile_url, {
            'first_name': 'نام آزمایشی', 'last_name': 'خانوادگی',
            'title': 'باریستا', 'bio': 'ده سال تجربهٔ رستوران',
            'show_on_menu': 'on',
        })
        owner_membership.refresh_from_db()
        owner.refresh_from_db()
        check('profile saves title and bio',
              posted.status_code == 302
              and owner_membership.title == 'باریستا'
              and owner_membership.bio == 'ده سال تجربهٔ رستوران'
              and owner_membership.show_on_menu is True,
              f'{posted.status_code}, {owner_membership.title}')
        check('profile saves the display name', owner.first_name == 'نام آزمایشی')

        hidden = client.post(profile_url, {
            'first_name': 'نام آزمایشی', 'last_name': 'خانوادگی',
            'title': 'باریستا', 'bio': '', 'show_on_menu': '',
        })
        owner_membership.refresh_from_db()
        check('profile can hide the team card',
              hidden.status_code == 302 and owner_membership.show_on_menu is False)

        if staff_membership:
            staff_client = Client()
            staff_client.force_login(staff_membership.user)
            check('staff can open their own profile',
                  staff_client.get(profile_url).status_code == 200,
                  str(staff_client.get(profile_url).status_code))
            settings_response = staff_client.get(settings_url)
            allowed = can(staff_membership.role, 'settings.manage')
            if not allowed:
                check('staff without settings.manage cannot open store settings',
                      settings_response.status_code == 403,
                      str(settings_response.status_code))

        # The «دربارهٔ ما» card: the Quill editor must be embedded locally and
        # its markup must be stored on the store.
        settings_html = client.get(settings_url).content.decode()
        check('store settings embeds the rich editor',
              'id="about-editor"' in settings_html
              and 'vendor/quill/quill.js' in settings_html
              and 'vendor/quill/quill.snow.css' in settings_html)
        client.post(settings_url, dict(payload, about_rich='<p>قصهٔ ما</p><script>x()</script>'))
        store.refresh_from_db()
        check('store settings saves the about text',
              '<p>قصهٔ ما</p>' in store.about_rich, repr(store.about_rich))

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
