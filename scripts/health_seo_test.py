"""Health probe, SEO endpoints and public legal pages."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:54} {detail}')


def main():
    client = Client()

    health = client.get('/health/')
    check('health endpoint responds', health.status_code in (200, 503), str(health.status_code))
    payload = json.loads(health.content)
    check('health reports database', payload['checks'].get('database') == 'ok')
    check('health reports Redis', payload['checks'].get('redis') == 'ok',
          str(payload['checks'].get('redis')))
    check('health reports worker', payload['checks'].get('worker') in ('ok', 'eager'),
          str(payload['checks'].get('worker')))
    check('healthy status matches HTTP code',
          (payload['status'] == 'ok') == (health.status_code == 200))

    robots = client.get('/robots.txt')
    check('robots.txt served', robots.status_code == 200
          and 'text/plain' in robots['Content-Type'])
    check('robots disallows private areas',
          all(route in robots.content.decode() for route in
              ('/dashboard/', '/manage/', '/api/', '/courier/')))
    check('robots advertises sitemap', 'Sitemap:' in robots.content.decode())

    sitemap = client.get('/sitemap.xml')
    body = sitemap.content.decode()
    check('sitemap.xml served', sitemap.status_code == 200
          and 'xml' in sitemap['Content-Type'])
    check('sitemap includes /m/cafe/', '/m/cafe/' in body)
    check('sitemap omits tenant panel', '/dashboard/' not in body)

    for label, url, needle in [
        ('privacy page', '/privacy/', 'سیاست حریم خصوصی'),
        ('terms page', '/terms/', 'شرایط استفاده'),
    ]:
        page = client.get(url)
        check(label, page.status_code == 200 and needle in page.content.decode(),
              str(page.status_code))

    landing = client.get('/')
    check('footer links privacy', 'core:privacy' not in landing.content.decode()
          and '/privacy/' in landing.content.decode())
    check('footer links terms', '/terms/' in landing.content.decode())


if __name__ == '__main__':
    main()
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed.')
    sys.exit(0 if passed == len(results) else 1)
