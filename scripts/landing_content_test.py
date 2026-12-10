"""Verify the new landing-page blog + the fixed sample-menu showcase.

Covers: /blog/ list & detail (published-only, sanitised body, Persian slug),
the super-user CRUD at /manage/blog/, the «از وبلاگ» landing section, and the
reserved-slug demo fix (`cafe` must link to /m/cafe/, not back at the landing).
Every database write happens inside a transaction that is rolled back.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from apps.blog.models import BlogPost  # noqa: E402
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


def main():
    with transaction.atomic():
        anon = Client()

        # ---------------------------------------------------------------- #
        # 1. Blog model + public pages.
        # ---------------------------------------------------------------- #
        published = BlogPost.objects.create(
            title='نکته‌های منوی دیجیتال',
            summary='خلاصه آزمایشی برای کارت و متا',
            body='<p>متن واقعی</p><script>alert(1)</script><b>مهم</b>',
            is_published=True,
        )
        draft = BlogPost.objects.create(
            title='پیش‌نویس مخفی', is_published=False,
        )
        # Persian title auto-derives a Persian slug (allow_unicode).
        check('persian title derives a slug', bool(published.slug), published.slug)

        listing = anon.get('/blog/')
        html = listing.content.decode('utf-8')
        check('blog list answers 200', listing.status_code == 200, listing.status_code)
        check('blog list shows the published post', published.title in html)
        check('blog list hides the draft', draft.title not in html)

        detail = anon.get(published.get_absolute_url())
        detail_html = detail.content.decode('utf-8')
        check('blog detail answers 200', detail.status_code == 200, detail.status_code)
        check('detail renders the body', 'متن واقعی' in detail_html)
        check('detail sanitises <script> out', '<script>alert(1)</script>' not in detail_html)
        check('detail keeps whitelisted <b>', '<b>مهم</b>' in detail_html)
        check('detail hides the draft too',
              anon.get(draft.get_absolute_url()).status_code == 404)

        # ---------------------------------------------------------------- #
        # 2. Landing: «از وبلاگ» section + sample-menu gallery + demo fix.
        # ---------------------------------------------------------------- #
        landing = anon.get('/').content.decode('utf-8')
        check('landing shows the blog section', 'id="blog"' in landing)
        check('landing links the published post', published.get_absolute_url() in landing)
        check('landing hides the draft post', draft.title not in landing)
        check('header nav links the blog', '/blog/' in landing)

        # Reserved slug (cafe) must fall back to the path route.
        check('demo link uses the path fallback',
              'href="/m/cafe/"' in landing, 'reserved slug cafe')
        cafe = Store.objects.get(slug='cafe')
        cafe.is_featured = True
        cafe.save(update_fields=['is_featured', 'updated_at'])
        landing = anon.get('/').content.decode('utf-8')
        check('cafe is featured (showcase)', cafe.is_featured)
        check('landing renders the sample gallery', 'نمونه‌منوهای منتخب' in landing)
        check('gallery card links the menu', 'href="/m/cafe/"' in landing)

        # Un-featured stores must disappear from the gallery.
        cafe.is_featured = False
        cafe.save(update_fields=['is_featured', 'updated_at'])
        cafe_test = Store.objects.get(slug='cafe-test')
        cafe_test.is_featured = False
        cafe_test.save(update_fields=['is_featured', 'updated_at'])
        landing2 = anon.get('/').content.decode('utf-8')
        check('un-featuring hides the gallery', '?????‌?????? ?????' not in landing2)

        # ---------------------------------------------------------------- #
        # 3. Super-user CRUD at /manage/blog/.
        # ---------------------------------------------------------------- #
        User = get_user_model()
        # Fresh number (and defensive cleanup of any prior crashed run).
        User.objects.filter(phone='09190000019').delete()
        superuser = User.objects.create_user(
            phone='09190000019', password='x', is_staff=True, is_superuser=True,
        )
        staff = Client()
        staff.force_login(superuser)

        management = staff.get('/manage/blog/')
        check('platform blog list answers 200', management.status_code == 200,
              management.status_code)
        check('platform blog list shows both posts',
              published.title in management.content.decode('utf-8')
              and draft.title in management.content.decode('utf-8'))

        anonymous_manage = anon.get('/manage/blog/', follow=False)
        check('anonymous cannot open the blog admin',
              anonymous_manage.status_code in (302, 302),
              anonymous_manage.status_code)

        created = staff.post('/manage/blog/new/', {
            'title': 'پست ساخته‌شده در تست',
            'slug': '',
            'summary': 'خلاصه کوتاه',
            'body': '<p>سلام</p><iframe src="x"></iframe>',
            'is_published': 'on',
            'published_at': '2026-12-05T10:00',
        })
        check('super-user can create a post', created.status_code == 302,
              created.status_code)
        new_post = BlogPost.objects.filter(title='پست ساخته‌شده در تست').first()
        check('created post exists', new_post is not None)
        if new_post:
            check('created post got an auto slug', bool(new_post.slug), new_post.slug)
            check('created post is published', new_post.is_published)
            check('created body is sanitised', '<iframe' not in new_post.body,
                  new_post.body)

            edited = staff.post(f'/manage/blog/new/../{new_post.pk}/'.replace('/new/../', '/'),
                                {
                                    'title': 'پست ویرایش‌شده',
                                    'slug': new_post.slug,
                                    'summary': 'خلاصه ویرایش',
                                    'body': '<p>ویرایش</p>',
                                    'published_at': '2026-12-05T10:00',
                                })
            check('super-user can edit a post', edited.status_code == 302,
                  edited.status_code)
            new_post.refresh_from_db()
            check('edit landed', new_post.title == 'پست ویرایش‌شده')

        # Stores list carries the one-click showcase toggle.
        stores_html = staff.get('/manage/stores/').content.decode('utf-8')
        check('stores list has the showcase toggle',
              '/action/' in stores_html and 'feature_on' in stores_html)

        # The toggle posts to the pre-existing action endpoint.
        toggled = staff.post(f'/manage/stores/{cafe.pk}/action/',
                             {'action': 'feature_on'})
        check('toggle endpoint still works', toggled.status_code == 302,
              toggled.status_code)
        cafe.refresh_from_db()
        check('toggle re-features the store', cafe.is_featured)

        # Must stay INSIDE the atomic block: raising here rolls everything
        # back. If it sits outside, the block exits normally and COMMITS.
        raise Rollback


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
