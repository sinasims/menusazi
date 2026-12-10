"""Remove uploaded media files that nothing references any more (orphans).

An orphan appears when a logo/product image is replaced (Django keeps the old
file), when an upload fails half-way, or when a row is deleted without its
file being removed.

Safety rules:
  * Dry run by default — pass ``--delete`` to actually remove files.
  * Files younger than ``--grace-minutes`` are never touched (in-flight
    uploads and images referenced by a rich-text draft that is not saved yet).
  * A file is kept when it is referenced by a ``FileField`` **or** by a URL
    (``/media/...``) inside a rich-text/plain field such as ``about_html`` or a
    blog ``body``.
  * Only paths inside ``settings.MEDIA_ROOT`` are considered; backups live in
    ``BASE_DIR/backups`` and are out of scope.

Usage::

    python manage.py cleanup_orphan_media                 # dry run
    python manage.py cleanup_orphan_media --delete
    python manage.py cleanup_orphan_media --delete --grace-minutes 60
"""
import logging
import re
import time
from pathlib import Path
from urllib.parse import unquote

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import models

logger = logging.getLogger('apps.core')

MEDIA_REF_RE = re.compile(r'/media/([^\s"\'<>()\\]+)')
# Fields that may contain a /media/ URL inside their text.
RICH_FIELD_RE = re.compile(
    r'html|body|content|summary|description|about|bio|note|comment|caption|alt',
    re.IGNORECASE,
)


def _norm(name) -> str:
    return str(name).replace('\\', '/').lstrip('/')


def referenced_media_names() -> set[str]:
    """Relative media paths still referenced by the database."""
    names: set[str] = set()
    for model in apps.get_models():
        file_fields = [
            f for f in model._meta.concrete_fields if isinstance(f, models.FileField)
        ]
        text_fields = [
            f for f in model._meta.concrete_fields
            if isinstance(f, (models.CharField, models.TextField))
            and RICH_FIELD_RE.search(f.name)
        ]
        if not file_fields and not text_fields:
            continue
        columns = [f.attname for f in file_fields]
        text_columns = [f.attname for f in text_fields]
        try:
            rows = model._base_manager.all().values_list(*(columns + text_columns))
        except Exception:  # pragma: no cover - unmanaged/broken model
            logger.warning('Skipping %s while scanning media references', model.__name__)
            continue
        offset = len(columns)
        for row in rows.iterator():
            for index, value in enumerate(row):
                if value in (None, ''):
                    continue
                if index < offset:
                    names.add(_norm(value))
                else:
                    for match in MEDIA_REF_RE.finditer(str(value)):
                        raw = _norm(match.group(1))
                        # Rich text stores URL-encoded paths; remember both.
                        names.add(raw)
                        names.add(unquote(raw))
    return names


class Command(BaseCommand):
    help = 'Delete uploaded media files that no database row or rich text references.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--delete', action='store_true',
            help='Actually delete the files (default is a dry run).',
        )
        parser.add_argument(
            '--grace-minutes', type=int, default=1440,
            help='Never delete files modified within the last N minutes (default 1440).',
        )
        parser.add_argument(
            '--exclude', action='append', default=[], metavar='PREFIX',
            help='Relative path prefix to never touch (repeatable).',
        )

    def handle(self, *args, **options):
        root = Path(settings.MEDIA_ROOT).resolve()
        do_delete = options['delete']
        grace = max(0, options['grace_minutes']) * 60
        excludes = tuple(
            str(p).replace('\\', '/').strip('/') for p in options['exclude'] if p
        )

        def excluded(rel: str) -> bool:
            for prefix in excludes:
                if rel == prefix or rel.startswith(prefix + '/'):
                    return True
            return False

        if not root.is_dir():
            self.stdout.write(f'MEDIA_ROOT does not exist: {root}')
            return

        referenced = referenced_media_names()
        cutoff = time.time() - grace
        root_prefix = root.as_posix() + '/'

        orphans, fresh, referenced_count = [], 0, len(referenced)
        total_bytes = 0

        for path in sorted(root.rglob('*')):
            if not path.is_file():
                continue
            resolved = path.resolve()
            if not resolved.as_posix().startswith(root_prefix):
                continue  # never follow a symlink outside MEDIA_ROOT
            rel = path.relative_to(root).as_posix()
            if rel in referenced:
                continue
            if excluded(rel):
                continue
            try:
                stat = path.stat()
            except OSError:  # pragma: no cover - race with another process
                continue
            if stat.st_mtime > cutoff:
                fresh += 1
                continue
            orphans.append(rel)
            total_bytes += stat.st_size

        self.stdout.write(
            f'scanned MEDIA_ROOT={root} | referenced={referenced_count} | '
            f'orphans={len(orphans)} ({total_bytes} bytes) | skipped_recent={fresh}'
        )

        if not orphans:
            return

        if not do_delete:
            for rel in orphans:
                self.stdout.write(f'  would delete: {rel}')
            self.stdout.write('Dry run — pass --delete to remove these files.')
            return

        removed, failed = 0, 0
        for rel in orphans:
            try:
                (root / rel).unlink()
                removed += 1
            except OSError:
                failed += 1
                logger.exception('Could not delete orphan media file %s', rel)
        logger.info(
            'Orphan media cleanup removed %s file(s), %s bytes, %s failed',
            removed, total_bytes, failed,
        )
        # Drop directories that became empty (never MEDIA_ROOT itself).
        for path in sorted(root.rglob('*'), key=lambda p: len(p.parts), reverse=True):
            if path.is_dir() and path != root:
                try:
                    path.rmdir()
                except OSError:
                    pass  # not empty (or raced with a new upload)
        self.stdout.write(self.style.SUCCESS(
            f'deleted {removed} file(s), {failed} failed, {total_bytes} bytes reclaimed'
        ))
