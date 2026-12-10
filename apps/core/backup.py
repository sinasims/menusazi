"""Encrypted database + media backup helpers shared by the CLI and Celery."""
import io
import json
import os
import zipfile
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core import management


class BackupError(RuntimeError):
    """Raised when a backup cannot be created or verified."""


def get_fernet():
    raw = (getattr(settings, 'BACKUP_KEY', '') or os.environ.get('BACKUP_KEY') or '').strip()
    if not raw:
        raise BackupError('BACKUP_KEY is not configured; add a Fernet key to .env.')
    try:
        return Fernet(raw.encode())
    except (ValueError, TypeError):
        raise BackupError('BACKUP_KEY is not a valid Fernet key.')


def build_archive():
    """Return ZIP bytes containing a JSON fixture dump and all uploaded media."""
    dump = io.StringIO()
    management.call_command(
        'dumpdata', '--natural-foreign', '--natural-primary',
        exclude=['contenttypes', 'auth.permission', 'sessions.Session'],
        stdout=dump, verbosity=0,
    )
    rows = json.loads(dump.getvalue())  # validate before writing anything
    if not isinstance(rows, list):
        raise BackupError('Unexpected dumpdata output.')

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('db.json', dump.getvalue())
        media_root = Path(settings.MEDIA_ROOT)
        if media_root.exists():
            for path in sorted(media_root.rglob('*')):
                if path.is_file():
                    archive.write(path, 'media/' + path.relative_to(media_root).as_posix())
    return buffer.getvalue(), len(rows)


def verify(path, fernet=None):
    """Decrypt and validate an archive without touching the database."""
    fernet = fernet or get_fernet()
    try:
        raw = fernet.decrypt(Path(path).read_bytes())
    except (InvalidToken, OSError) as exc:
        raise BackupError(f'Backup could not be decrypted: {exc}')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        broken = archive.testzip()
        if broken:
            raise BackupError(f'Corrupt entry in backup: {broken}')
        if 'db.json' not in archive.namelist():
            raise BackupError('Backup has no db.json.')
        rows = json.loads(archive.read('db.json'))
        if not isinstance(rows, list):
            raise BackupError('db.json is not a fixture list.')
    return len(rows), len(archive.namelist())


def create_backup():
    """Create, verify and return the path of a new encrypted backup."""
    fernet = get_fernet()
    target_dir = Path(settings.BASE_DIR) / 'backups'
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f'backup_{datetime.now().strftime("%Y%m%d_%H%M%S")}.enc'
    payload, _ = build_archive()
    target.write_bytes(fernet.encrypt(payload))
    rows, entries = verify(target, fernet)
    if rows == 0:
        raise BackupError('Refusing to keep an empty backup.')
    return target, rows, entries
