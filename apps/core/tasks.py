"""Periodic platform maintenance tasks (PRD 26)."""
import logging
import os
import re
import requests
from datetime import date, datetime
from pathlib import Path

from celery import shared_task

from .backup import BackupError, create_backup, get_fernet

logger = logging.getLogger(__name__)


def _send_telegram_message(bot_token, chat_id, text, parse_mode='HTML'):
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


def _send_telegram_document(bot_token, chat_id, file_path, caption=None):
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


def _collect_daily_errors(log_date=None):
    """Collect ERROR-level logs from django.log and error.log for a given date."""
    if log_date is None:
        log_date = date.today()

    log_date_str = log_date.strftime('%Y-%m-%d')
    errors = []

    from django.conf import settings
    LOG_DIR = Path(settings.BASE_DIR) / 'logs'
    ERROR_LOG = LOG_DIR / 'error.log'
    DJANGO_LOG = LOG_DIR / 'django.log'

    # Check error.log (ERROR level only)
    if ERROR_LOG.exists():
        try:
            content = ERROR_LOG.read_text(encoding='utf-8', errors='replace')
            today_errors = [line for line in content.splitlines()
                            if line.strip() and log_date_str in line[:20]]
            errors.extend(today_errors)
        except Exception:
            pass

    # Check django.log for ERROR level entries from today
    if DJANGO_LOG.exists():
        try:
            content = DJANGO_LOG.read_text(encoding='utf-8', errors='replace')
            today_errors = []
            for line in content.splitlines():
                if log_date_str in line[:20] and ' ERROR ' in line:
                    today_errors.append(line)
            errors.extend(today_errors)
        except Exception:
            pass

    error_count = len(errors)

    if error_count == 0:
        return 0, "✅ <b>هیچ خطایی در امروز ثبت نشده است.</b>"

    # Group by logger for readability
    by_logger = {}
    for err in errors:
        match = re.search(r'\]\s+(\S+)\s+', err)
        logger_name = match.group(1) if match else 'unknown'
        by_logger.setdefault(logger_name, []).append(err)

    lines = [f"⚠️ <b>{error_count} خطا در {date.today().strftime('%Y/%m/%d')}:</b>\n"]
    for logger_name, errs in sorted(by_logger.items()):
        lines.append(f"<b>{logger_name}</b>: {len(errs)} مورد")
        for err in errs[:3]:
            short = err[:200] + ('...' if len(err) > 200 else '')
            lines.append(f"  <code>{short}</code>")
        if len(errs) > 3:
            lines.append(f"  <i>و {len(errs) - 3} مورد دیگر...</i>")
        lines.append("")

    return error_count, "\n".join(lines)


def _format_backup_info(backup_path, rows, entries):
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
        f"📂 مسیر: <code>{Path(backup_path).name}</code>"
    )


@shared_task(name='core.cleanup_orphan_media')
def cleanup_orphan_media(grace_minutes: int = 2880):
    """Nightly removal of media files that no row or rich text references.

    A 48 h grace period keeps fresh uploads and images referenced by an
    unsaved rich-text draft safe.
    """
    from django.core.management import call_command

    try:
        call_command(
            'cleanup_orphan_media', delete=True,
            grace_minutes=grace_minutes, verbosity=0,
        )
    except Exception:
        logger.exception('Orphan media cleanup failed')
        return {'ok': False}
    logger.info('Orphan media cleanup finished (grace=%s minutes)', grace_minutes)
    return {'ok': True}


@shared_task(name='core.backup_database')
def backup_database():
    """Nightly encrypted backup of the database and uploaded media.

    Also sends the backup to Telegram and includes a daily error summary.
    """
    from django.conf import settings

    # Telegram config
    TELEGRAM_API_BASE = getattr(settings, 'TELEGRAM_API_BASE', None) or os.environ.get('TELEGRAM_API_BASE', 'https://api.telegram.org')
    BACKUP_BOT_TOKEN = getattr(settings, 'TELEGRAM_BACKUP_BOT_TOKEN', None) or os.environ.get('TELEGRAM_BACKUP_BOT_TOKEN')
    BACKUP_CHAT_ID = getattr(settings, 'TELEGRAM_BACKUP_CHAT_ID', None) or os.environ.get('TELEGRAM_BACKUP_CHAT_ID')

    # Step 1: Create backup
    try:
        target, rows, entries = create_backup()
    except BackupError as exc:
        logger.exception('Encrypted backup failed')
        if BACKUP_BOT_TOKEN and BACKUP_CHAT_ID:
            try:
                error_msg = f"❌ <b>بک‌آپ با خطا مواجه شد:</b>\n<code>{exc}</code>"
                _send_telegram_message(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, error_msg)
            except Exception:
                pass
        return {'ok': False, 'error': str(exc)}
    except Exception:
        logger.exception('Encrypted backup failed unexpectedly')
        return {'ok': False, 'error': 'Unexpected error'}

    logger.info('Encrypted backup stored at %s (%s rows, %s entries)', target, rows, entries)

    # Step 2: Collect today's errors
    error_count, error_summary = _collect_daily_errors()

    # Step 3: Send backup file to Telegram
    if BACKUP_BOT_TOKEN and BACKUP_CHAT_ID:
        try:
            caption = _format_backup_info(target, rows, entries)
            _send_telegram_document(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, target, caption)
            logger.info('Backup sent to Telegram: %s', target)
        except Exception as exc:
            logger.exception('Failed to send backup to Telegram')
            try:
                error_msg = f"❌ <b>ارسال بک‌آپ به تلگرام thất bại:</b>\n<code>{exc}</code>"
                _send_telegram_message(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, error_msg)
            except Exception:
                pass

        # Step 4: Send error summary
        try:
            _send_telegram_message(BACKUP_BOT_TOKEN, BACKUP_CHAT_ID, error_summary)
            logger.info('Error summary sent to Telegram')
        except Exception as exc:
            logger.exception('Failed to send error summary to Telegram')

    return {'ok': True, 'path': str(target), 'rows': rows, 'entries': entries, 'errors_today': error_count}
