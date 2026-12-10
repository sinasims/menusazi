#!/usr/bin/env python
"""Daily backup script with Telegram notification.

Creates an encrypted backup, sends it to a Telegram chat, and includes
a summary of errors from the application logs for that day.

Usage:
    python scripts/daily_backup.py

Environment variables required:
    - BACKUP_KEY: Fernet key for encryption
    - TELEGRAM_BACKUP_BOT_TOKEN: Bot token from @BotFather
    TELEGRAM_BACKUP_CHAT_ID: Chat ID (channel, group, or user) to receive backups

Run daily via cron or Celery beat:
    0 3 * * * /path/to/venv/bin/python /path/to/scripts/daily_backup.py

The script:
1. Creates an encrypted backup (database + media)
2. Collects ERROR-level logs from the current day
3. Sends the backup file to Telegram
4. Sends a summary message with backup info and error summary
"""
import io
import os
import re
import sys
import zipfile
from datetime import datetime, time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from apps.core.backup import BackupError, create_backup, get_fernet  # noqa: E402


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
TELEGRAM_API_BASE = getattr(settings, 'TELEGRAM_API_BASE', None) or os.environ.get('TELEGRAM_API_BASE', 'https://api.telegram.org')
BACKUP_BOT_TOKEN = getattr(settings, 'TELEGRAM_BACKUP_BOT_TOKEN', None) or os.environ.get('TELEGRAM_BACKUP_BOT_TOKEN')
BACKUP_CHAT_ID = getattr(settings, 'TELEGRAM_BACKUP_CHAT_ID', None) or os.environ.get('TELEGRAM_BACKUP_CHAT_ID')

# Log directory
LOG_DIR = Path(settings.BASE_DIR) / 'logs'
ERROR_LOG = LOG_DIR / 'error.log'
DJANGO_LOG = LOG_DIR / 'django.log'

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def send_telegram_message(bot_token, chat_id, text, parse_mode='HTML'):
    """Send a text message to Telegram."""
    url = f'https://api.telegram.org/bot{bot_token}/sendMessage'
    payload = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': parse_mode,
        'disable_web_page_preview': True,
    }
    response = requests.post(url, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()


def send_telegram_document(bot_token, chat_id, file_path, caption=None):
    """Send a document file to Telegram."""
    url = f'https://api.telegram.org/bot{bot_token}/sendDocument'
    with open(file_path, 'rb') as f:
        files = {'document': (Path(file_path).name, f)}
        data = {'chat_id': chat_id}
        if caption:
            data['caption'] = caption
            data['parse_mode'] = 'HTML'
        response = requests.post(url, data=data, files=files, timeout=120)
    response.raise_for_status()
    return response.json()


def collect_daily_errors(log_date=None):
    """Collect ERROR-level logs from django.log and error.log for a given date.

    Returns a tuple: (error_count, formatted_error_summary)
    """
    if log_date is None:
        log_date = datetime.now().date()

    date_str = log_date.strftime('%Y-%m-%d')
    errors = []

    # Check error.log (ERROR level only)
    if ERROR_LOG.exists():
        try:
            content = ERROR_LOG.read_text(encoding='utf-8', errors='replace')
            # Filter for today's date (logs have timestamp like [2026-12-10 14:30:45,123])
            today_errors = [line for line in content.splitlines()
                            if line.strip() and log_date.strftime('%Y-%m-%d') in line[:20]]
            errors.extend(today_errors)
        except Exception:
            pass

    # Check django.log for ERROR level entries from today
    if DJANGO_LOG.exists():
        try:
            content = DJANGO_LOG.read_text(encoding='utf-8', errors='replace')
            # Django logs format: [2026-12-10 14:30:45,123] ERROR logger message
            today_errors = []
            for line in content.splitlines():
                if log_date.strftime('%Y-%m-%d') in line[:20] and ' ERROR ' in line:
                    today_errors.append(line)
            errors.extend(today_errors)
        except Exception:
            pass

    error_count = len(errors)

    if error_count == 0:
        summary = "✅ <b>هیچ خطایی در امروز ثبت نشده است.</b>"
    else:
        # Group by logger for readability
        by_logger = {}
        for err in errors:
            # Extract logger name if possible
            match = re.search(r'\]\s+(\S+)\s+', err)
            logger = match.group(1) if match else 'unknown'
            by_logger.setdefault(logger, []).append(err)

        lines = [f"⚠️ <b>{error_count} خطا در {log_date.strftime('%Y/%m/%d')}:</b>\n"]
        for logger, errs in sorted(by_logger.items()):
            lines.append(f"<b>{logger}</b>: {len(errs)} مورد")
            # Show first 3 errors per logger
            for err in errs[:3]:
                # Truncate long lines
                short = err[:200] + ('...' if len(err) > 200 else '')
                lines.append(f"  <code>{short}</code>")
            if len(errs) > 3:
                lines.append(f"  <i>و {len(errs) - 3} مورد دیگر...</i>")
            lines.append("")

        summary = "\n".join(lines)

    return error_count, summary


def format_backup_info(backup_path, rows, entries):
    """Format backup information for Telegram caption."""
    size_mb = Path(backup_path).stat().st_size / 1024 / 1024
    now = datetime.now().strftime('%Y/%m/%d %H:%M:%S')

    return (
        f"📦 <b>بک‌آپ روزانه منوسازی</b>\n"
        f"📅 تاریخ: {now}\n"
        f"📊 ردیف‌های دیتابیس: {rows:,}\n"
        f"📁 فایل‌های آرشیو: {entries:,}\n"
        f"💾 حجم فایل: {size_mb:.2f} MB\n"
        f"🔐 رمزگذاری: Fernet (AES-128)\n"
        f"📂 مسیر: <code>{backup_path.name}</code>"
    )


def main():
    print("=" * 60)
    print("📦 Daily Backup with Telegram Notification")
    print("=" * 60)

    # Validate configuration
    if not BACKUP_BOT_TOKEN:
        raise SystemExit("❌ TELEGRAM_BACKUP_BOT_TOKEN not configured in .env")
    if not BACKUP_CHAT_ID:
        raise SystemExit("❌ TELEGRAM_BACKUP_CHAT_ID not configured in .env")

    # Step 1: Create backup
    print("\n📦 Creating backup...")
    try:
        backup_path, rows, entries = create_backup()
        print(f"✅ Backup created: {backup_path}")
        print(f"   Rows: {rows:,}, Entries: {entries:,}")
    except BackupError as exc:
        error_msg = f"❌ <b>بک‌آپ با خطا مواجه شد:</b>\n<code>{exc}</code>"
        send_telegram_message(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, error_msg)
        raise SystemExit(str(exc))

    # Step 2: Collect today's errors
    print("\n🔍 Collecting today's errors...")
    error_count, error_summary = collect_daily_errors()
    print(f"   Errors found: {error_count}")

    # Step 3: Send backup file to Telegram
    print("\n📤 Sending backup to Telegram...")
    try:
        caption = format_backup_info(backup_path, rows, entries)
        send_telegram_document(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, backup_path, caption)
        print("✅ Backup file sent successfully")
    except Exception as exc:
        error_msg = f"❌ <b>ارسال بک‌آپ به تلگرام thất bại:</b>\n<code>{exc}</code>"
        send_telegram_message(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, error_msg)
        raise SystemExit(f"Failed to send backup: {exc}")

    # Step 4: Send error summary
    print("\n📋 Sending error summary...")
    try:
        send_telegram_message(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, error_summary)
        print("✅ Error summary sent")
    except Exception as exc:
        print(f"⚠️ Failed to send error summary: {exc}")

    print("\n" + "=" * 60)
    print("✅ Daily backup completed successfully!")
    print("=" * 60)


if __name__ == '__main__':
    main()
