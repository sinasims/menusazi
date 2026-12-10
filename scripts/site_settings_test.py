"""Verify admin-editable site settings and landing content.

Covers the ``SiteSettings`` singleton (brand/socials/contact/hero copy), the
editable landing feature cards and FAQ, env fallbacks, the admin access rules
(super-user only, singleton, no delete) and that SEO output (OG, Twitter,
JSON-LD ``sameAs``) follows the admin values instead of hardcoded ones.

Every database write happens inside a transaction that is rolled back.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.exceptions import ValidationError  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402

from apps.core.models import LandingFAQ, LandingFeature, SiteSettings  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    extra = f'  [{detail}]' if detail else ''
    print(f'{"OK " if ok else "FAIL"} {label:52}{extra}')
    return ok


def meta(html, attr, name):
    match = re.search(
        rf'<meta {attr}="{re.escape(name)}" content="([^"]*)"', html,
    )
    return match.group(1) if match else ''


def ld_graphs(html):
    graphs = []
    for block in re.findall(
        # Attributes after the MIME type are legal (and this project's CSP
        # middleware stamps a nonce onto every inline block).
        r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S,
    ):
        try:
            graphs.append(json.loads(block.strip()))
        except json.JSONDecodeError:
            graphs.append(None)
    return graphs


def organization(html):
    for graph in ld_graphs(html):
        if not isinstance(graph, dict):
            continue
        for node in graph.get('@graph', []):
            if node.get('@type') == 'Organization':
                return node
    return {}


class Rollback(Exception):
    """Used to unwind the outer atomic block after all checks."""


def main():
    with transaction.atomic():
        anon = Client()
        site = SiteSettings.objects.get(pk=1)

        # ---------------------------------------------------------------- #
        # 1. Singleton behaviour and text normalisation.
        # ---------------------------------------------------------------- #
        check('seeded SiteSettings row exists', SiteSettings.objects.count() == 1)
        site.pk = 99
        site.save()
        check('save() pins the singleton to pk=1',
              SiteSettings.objects.count() == 1
              and SiteSettings.objects.filter(pk=1).exists())
        site.refresh_from_db()

        site.brand_name = '  Test\x00Brand   Name  '
        site.save()
        site.refresh_from_db()
        check('brand text is normalised', site.brand_name == 'TestBrand Name',
              repr(site.brand_name))

        # ---------------------------------------------------------------- #
        # 2. Admin values override env and drive OG/Twitter/JSON-LD.
        # ---------------------------------------------------------------- #
        with override_settings(
            BRAND_NAME='EnvBrand', BRAND_NAME_LATIN='EnvLatin',
            BRAND_TAGLINE='EnvTagline',
            SOCIAL_INSTAGRAM='', SOCIAL_TWITTER='', SOCIAL_LINKEDIN='',
            SOCIAL_TELEGRAM='', SOCIAL_YOUTUBE='',
        ):
            site.brand_name = 'BrandX'
            site.brand_name_latin = 'BrandX Latin'
            site.brand_tagline = 'Tagline X'
            site.support_phone = '02100000000'
            site.social_instagram = 'https://www.instagram.com/brandx'
            site.social_twitter = '@brandx'
            site.social_linkedin = 'brandx'
            site.social_telegram = ''
            site.social_youtube = ''
            site.save()

            html = anon.get('/').content.decode('utf-8')
            check('landing answers 200', anon.get('/').status_code == 200)
            check('og:site_name uses admin brand',
                  meta(html, 'property', 'og:site_name') == 'BrandX',
                  meta(html, 'property', 'og:site_name'))
            check('twitter:site uses admin handle',
                  meta(html, 'name', 'twitter:site') == '@brandx',
                  meta(html, 'name', 'twitter:site'))
            check('admin brand appears in the page', 'BrandX' in html)

            org = organization(html)
            check('JSON-LD Organization name is the admin brand',
                  org.get('name') == 'BrandX', org.get('name'))
            check('JSON-LD alternateName is the admin latin name',
                  org.get('alternateName') == 'BrandX Latin',
                  org.get('alternateName'))
            check('JSON-LD sameAs comes from admin socials',
                  org.get('sameAs') == [
                      'https://www.instagram.com/brandx',
                      'https://x.com/brandx',
                      'https://www.linkedin.com/company/brandx',
                  ], org.get('sameAs'))
            check('JSON-LD contactPoint uses the admin phone',
                  (org.get('contactPoint') or {}).get('telephone') == '02100000000')
            check('all landing JSON-LD blocks are valid',
                  all(graph is not None for graph in ld_graphs(html)))
            check('legacy brand is not rendered',
                  'کافه‌یار' not in html)
            # Plan features are mapped to the admin brand (legacy or stale value).
            from apps.subscriptions.models import SubscriptionPlan
            plan = SubscriptionPlan.objects.order_by('sort').first()
            if plan:
                plan.features = (plan.features or []) + ['حذف نشان «ساخته‌شده با کافه‌یار»']
                plan.save(update_fields=['features'])
            html = anon.get('/').content.decode('utf-8')
            check('legacy plan feature is rebranded',
                  'ساخته‌شده با BrandX' in html)

            # ------------------------------------------------------------ #
            # 3. Hero / section copy is editable.
            # ------------------------------------------------------------ #
            site.hero_badge = 'Badge X'
            site.hero_title_prefix = 'Prefix X'
            site.hero_title_highlight = 'Highlight X'
            site.hero_title_suffix = 'Suffix X'
            site.hero_subtitle = 'Subtitle X'
            site.features_title = 'Features X'
            site.features_subtitle = 'Features Sub X'
            site.faq_title = 'FAQ X'
            site.save()

            html = anon.get('/').content.decode('utf-8')
            for value in ('Badge X', 'Prefix X', 'Highlight X', 'Suffix X',
                          'Subtitle X', 'Features X', 'Features Sub X', 'FAQ X'):
                check(f'landing renders «{value}»', value in html)

            # ------------------------------------------------------------ #
            # 4. Editable feature cards and FAQ rows.
            # ------------------------------------------------------------ #
            feature = LandingFeature.objects.create(
                icon='★', title='Feature Admin', text='Feature body admin',
                sort_order=999,
            )
            faq = LandingFAQ.objects.create(
                question='Question Admin?', answer='Answer admin.',
                sort_order=999,
            )
            html = anon.get('/').content.decode('utf-8')
            check('admin feature card renders', 'Feature Admin' in html)
            check('admin FAQ entry renders', 'Question Admin?' in html)

            feature.is_active = False
            feature.save(update_fields=['is_active'])
            faq.is_active = False
            faq.save(update_fields=['is_active'])
            html = anon.get('/').content.decode('utf-8')
            check('inactive feature card is hidden', 'Feature Admin' not in html)
            check('inactive FAQ entry is hidden', 'Question Admin?' not in html)

            # Empty tables fall back to the built-in defaults.
            LandingFeature.objects.all().delete()
            LandingFAQ.objects.all().delete()
            html = anon.get('/').content.decode('utf-8')
            check('features fall back to defaults', 'زیردامنه اختصاصی' in html)
            check('FAQ falls back to defaults',
                  'مشتری برای دیدن منو باید اپلیکیشن نصب کند؟' in html)

            # ------------------------------------------------------------ #
            # 5. Blank admin fields fall back to env; empty socials omit
            #    sameAs and twitter:site entirely.
            # ------------------------------------------------------------ #
            for field in (
                'brand_name', 'brand_name_latin', 'brand_tagline',
                'support_phone', 'support_email', 'default_meta_description',
                'social_instagram', 'social_twitter', 'social_linkedin',
                'social_telegram', 'social_youtube',
            ):
                setattr(site, field, '')
            site.save()

            html = anon.get('/').content.decode('utf-8')
            check('blank brand falls back to env',
                  meta(html, 'property', 'og:site_name') == 'EnvBrand',
                  meta(html, 'property', 'og:site_name'))
            org = organization(html)
            check('fallback creates no sameAs',
                  'sameAs' not in json.dumps(org, ensure_ascii=False))
            check('fallback creates no twitter:site',
                  not meta(html, 'name', 'twitter:site'))
            check('fallback JSON-LD stays valid',
                  all(graph is not None for graph in ld_graphs(html)))

        # ---------------------------------------------------------------- #
        # 6. Admin access rules: super-user only, singleton, no delete.
        # ---------------------------------------------------------------- #
        User = get_user_model()
        User.objects.filter(phone__in=['09190000077', '09190000078']).delete()
        superuser = User.objects.create_user(
            phone='09190000077', password='x',
            is_staff=True, is_superuser=True,
        )
        staff_user = User.objects.create_user(
            phone='09190000078', password='x',
            is_staff=True, is_superuser=False,
        )

        super_client = Client()
        super_client.force_login(superuser)
        staff_client = Client()
        staff_client.force_login(staff_user)
        anon_client = Client()

        changelist = super_client.get('/django-admin/core/sitesettings/')
        check('super-user sees the settings changelist',
              changelist.status_code == 200, changelist.status_code)
        change = super_client.get('/django-admin/core/sitesettings/1/change/')
        check('super-user sees the settings form',
              change.status_code == 200, change.status_code)

        add = super_client.get('/django-admin/core/sitesettings/add/')
        check('singleton cannot be added twice', add.status_code == 403,
              add.status_code)

        staff_access = staff_client.get('/django-admin/core/sitesettings/')
        check('non-superuser staff is denied',
              staff_access.status_code in (302, 403), staff_access.status_code)
        anon_access = anon_client.get('/django-admin/core/sitesettings/')
        check('anonymous is redirected/denied',
              anon_access.status_code in (302, 403), anon_access.status_code)

        legacy_changelist = super_client.get('/django-admin/core/landingfeature/')
        check('feature cards are managed in the admin',
              legacy_changelist.status_code == 200,
              legacy_changelist.status_code)
        faq_changelist = super_client.get('/django-admin/core/landingfaq/')
        check('FAQ entries are managed in the admin',
              faq_changelist.status_code == 200, faq_changelist.status_code)

        # Model-level validation for required copy.
        blank_feature = LandingFeature(icon='', title='   ', text='')
        try:
            blank_feature.full_clean()
            invalid = False
        except ValidationError:
            invalid = True
        check('empty feature title is rejected', invalid)

        raise Rollback  # inside the atomic block, so every change rolls back


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
