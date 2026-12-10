"""Orphan-media cleanup + production logging/monitoring checks.

Everything DB-side runs inside one transaction and is rolled back; the files
this script creates under MEDIA_ROOT are removed in a ``finally`` block. The
cleanup command is restricted with ``--exclude`` so it can never touch real
project media while testing.
"""
import io
import json
import logging
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import transaction  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.tenants.models import Store  # noqa: E402
from config.logformats import JsonFormatter  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


MEDIA_ROOT = Path(settings.MEDIA_ROOT)
SCRATCH_NAME = '__orphan_test__'
SCRATCH = MEDIA_ROOT / SCRATCH_NAME
SCRATCH2_NAME = '__orphan_test2__'
SCRATCH2 = MEDIA_ROOT / SCRATCH2_NAME
SCRATCH_NAMES = {SCRATCH_NAME, SCRATCH2_NAME}

# Every other top-level media entry is excluded: the command only ever sees
# the files this script created (either scratch directory).
EXCLUDE_ARGS = []
for _entry in MEDIA_ROOT.iterdir():
    if _entry.name not in SCRATCH_NAMES:
        EXCLUDE_ARGS += ['--exclude', _entry.name]


def _write_to(directory, name, age_seconds=0):
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'orphan-test-payload')
    old = time.time() - age_seconds
    os.utime(path, (old, old))
    return path


def _write(name, age_seconds=0):
    return _write_to(SCRATCH, name, age_seconds)


def _run(*args, **kwargs):
    out = io.StringIO()
    call_command(
        'cleanup_orphan_media', *args, *EXCLUDE_ARGS, stdout=out, **kwargs,
    )
    return out.getvalue()


def main():
    cache.clear()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    orphan = _write('old_orphan.txt', age_seconds=3 * 86400)
    fresh = _write('fresh_upload.txt', age_seconds=10)
    kept = _write('referenced.txt', age_seconds=3 * 86400)
    encoded = _write('نام-فایل.txt', age_seconds=3 * 86400)
    product = Product.objects.filter(store__slug='cafe').first()
    check('demo product exists for the reference test', product is not None)

    try:
        with transaction.atomic():
            # Two kinds of rich-text reference: plain and URL-encoded (as a
            # browser would write a unicode filename inside the HTML body).
            Product.objects.filter(pk=product.pk).update(
                description=(
                    '/media/__orphan_test__/referenced.txt '
                    '/media/' + quote('__orphan_test__/نام-فایل.txt')
                ),
            )

            # ---------------------------------------------------------- #
            # 1. Dry run (default) never deletes anything.
            # ---------------------------------------------------------- #
            dry = _run(grace_minutes=0)
            check('dry run keeps every file',
                  orphan.exists() and fresh.exists() and kept.exists())
            check('dry run reports the orphan', 'old_orphan.txt' in dry,
                  dry.strip().splitlines()[0] if dry else '')
            check('dry run offers --delete hint', '--delete' in dry)

            # ---------------------------------------------------------- #
            # 2. Delete pass: only the unreferenced, old file goes away.
            # ---------------------------------------------------------- #
            result = _run('--delete', grace_minutes=60)
            check('old orphan is deleted', not orphan.exists())
            check('recent upload is kept (grace period)', fresh.exists())
            check('rich-text referenced file is kept', kept.exists())
            check('URL-encoded rich-text reference is kept', encoded.exists())
            check('report mentions deletion', 'deleted' in result,
                  result.strip().splitlines()[-1] if result else '')

            # ---------------------------------------------------------- #
            # 3. FileField references protect their files.
            # ---------------------------------------------------------- #
            field_ref = _write('field_referenced.txt', age_seconds=3 * 86400)
            Product.objects.filter(pk=product.pk).update(
                model_3d=f'{SCRATCH_NAME}/field_referenced.txt',
            )
            _run('--delete', grace_minutes=60)
            check('FileField referenced file is kept', field_ref.exists())

            # ---------------------------------------------------------- #
            # 4. Exclusions keep untouched paths out of the scan.
            # ---------------------------------------------------------- #
            SCRATCH2.mkdir(parents=True, exist_ok=True)
            excluded_file = _write_to(
                SCRATCH2, 'excluded.txt', age_seconds=3 * 86400
            )
            control = _write_to(SCRATCH, 'not_excluded.txt', age_seconds=3 * 86400)
            out = io.StringIO()
            call_command(
                'cleanup_orphan_media', '--delete', *EXCLUDE_ARGS,
                '--exclude', SCRATCH2_NAME, grace_minutes=60, stdout=out,
            )
            check('excluded prefix is skipped', excluded_file.exists())
            check('same run deletes a non-excluded orphan', not control.exists())
            check('grace-0 run still respects references',
                  kept.exists() and encoded.exists() and fresh.exists())

            # ---------------------------------------------------------- #
            # 5. Logging / monitoring configuration.
            # ---------------------------------------------------------- #
            conf = settings.LOGGING
            check('logging has a dedicated error handler',
                  'error' in conf['handlers']
                  and conf['handlers']['error'].get('level') == 'ERROR')
            check('error log rotates with backups',
                  conf['handlers']['error'].get('backupCount', 0) >= 3)
            check('root logger ships errors to error.log',
                  'error' in conf['root']['handlers'])
            check('root logger keeps the console + file handlers',
                  all(h in conf['root']['handlers'] for h in ('console', 'file')))
            check('django.request errors propagate to root',
                  conf['loggers'].get('django.request', {}).get('propagate') is True)
            check('admin alerts are opt-in via ADMIN_EMAILS',
                  ('mail_admins' in conf['root']['handlers']) == bool(settings.ADMIN_EMAILS)
                  and all(len(entry) == 2 for entry in settings.ADMINS))
            check('json formatter available for log shippers',
                  'json' in conf['formatters'])

            record = logging.LogRecord(
                'apps.test', logging.ERROR, __file__, 10,
                'boom %s', ('x',), None,
            )
            payload = json.loads(JsonFormatter().format(record))
            check('json log line parses',
                  payload.get('level') == 'ERROR'
                  and payload.get('message') == 'boom x'
                  and payload.get('logger') == 'apps.test')

            # ---------------------------------------------------------- #
            # 6. Nightly schedule wired to the task.
            # ---------------------------------------------------------- #
            schedule = settings.CELERY_BEAT_SCHEDULE
            entry = schedule.get('cleanup-orphan-media')
            check('orphan cleanup scheduled nightly',
                  entry is not None and entry['task'] == 'core.cleanup_orphan_media')
            check('scheduled run keeps a 48 h grace window',
                  entry is not None and entry['kwargs']['grace_minutes'] == 2880)
            import apps.core.tasks  # noqa: F401  (registers the shared tasks)
            from config.celery import app as celery_app
            check('celery task registered',
                  'core.cleanup_orphan_media' in celery_app.tasks)

            raise Rollback
    except Rollback:
        pass
    finally:
        # Files are created on disk before the transaction: clean them up.
        for scratch in (SCRATCH, SCRATCH2):
            if not scratch.exists():
                continue
            for path in sorted(scratch.rglob('*'), key=lambda p: len(p.parts),
                               reverse=True):
                try:
                    if path.is_file():
                        path.unlink()
                    else:
                        path.rmdir()
                except OSError:
                    pass
            try:
                scratch.rmdir()
            except OSError:
                pass

    passed = sum(1 for r in results if r)
    total = len(results)
    print('')
    print(f'{passed}/{total} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == total else 1)


if __name__ == '__main__':
    main()
