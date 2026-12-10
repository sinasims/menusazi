"""Restore an encrypted backup created by ``scripts/backup.py``.

DANGER: ``--confirm`` replaces the current database and media files.

Usage:
    $env:BACKUP_KEY = "<Fernet key from .env>"
    python scripts/restore_backup.py backups/backup_....enc --confirm
"""
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core import management  # noqa: E402

from cryptography.fernet import Fernet, InvalidToken  # noqa: E402


def main(argv):
    if len(argv) != 2 or argv[1] != '--confirm':
        raise SystemExit(
            'This replaces the current database and media. '
            'Usage: python scripts/restore_backup.py <file.enc> --confirm'
        )
    key = (os.environ.get('BACKUP_KEY') or '').strip()
    if not key:
        raise SystemExit('BACKUP_KEY is not set — add a Fernet key to .env first.')
    source = Path(argv[0])
    try:
        raw = Fernet(key.encode()).decrypt(source.read_bytes())
    except (InvalidToken, OSError, ValueError) as exc:
        raise SystemExit(f'Backup could not be decrypted: {exc}')

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if archive.testzip():
                raise SystemExit('Backup is corrupt.')
            archive.extractall(root)
        db_file = root / 'db.json'
        if not json.loads(db_file.read_text(encoding='utf-8')):
            raise SystemExit('Backup has no rows to restore.')

        management.call_command('flush', interactive=False, verbosity=0)
        management.call_command('loaddata', str(db_file), verbosity=1)

        media_source = root / 'media'
        if media_source.exists():
            media_root = Path(settings.MEDIA_ROOT)
            media_root.mkdir(parents=True, exist_ok=True)
            for path in media_source.rglob('*'):
                if path.is_file():
                    target = media_root / path.relative_to(media_source)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
    print('Restore complete. Run `python manage.py migrate` if the backup came '
          'from an older schema.')


if __name__ == '__main__':
    main(sys.argv[1:])
