"""CLI for encrypted database + media backups (PRD 26).

Usage:
    python scripts/backup.py
    python scripts/backup.py --verify backups/backup_....enc

The Fernet key lives only in ``.env`` (never in ``.env.example``). Generate a
key with::

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from apps.core.backup import BackupError, create_backup, get_fernet, verify  # noqa: E402


def main(argv):
    try:
        if argv and argv[0] == '--verify':
            if len(argv) != 2:
                raise SystemExit('Usage: python scripts/backup.py --verify <file.enc>')
            rows, entries = verify(argv[1])
            print(f'OK: {rows} database rows, {entries} archive entries verified.')
            return
        target, rows, entries = create_backup()
    except BackupError as exc:
        raise SystemExit(str(exc))
    print(f'Backup created: {target}')
    print(f'{rows} database rows, {entries} archive entries, '
          f'{target.stat().st_size / 1024 / 1024:.2f} MB (encrypted).')


if __name__ == '__main__':
    main(sys.argv[1:])
