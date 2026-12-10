"""External notification providers.

Credentials stay in settings/.env. Providers only talk to the outside world;
quota accounting and logging live in ``services.py``.
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class SmsIrOrderProvider:
    """SMS.ir verification template used for order alerts.

    Template parameters (registered in the SMS.ir panel):
    ``order_no``, ``summary``, ``total``.
    """

    VERIFY_URL = 'https://api.sms.ir/v1/send/verify'

    def send(self, *, phone: str, order_no: str, summary: str, total: str):
        template_id = str(getattr(settings, 'SMSIR_ORDER_TEMPLATE_ID', '') or '').strip()
        if not settings.SMSIR_API_KEY or not template_id.isdigit():
            raise RuntimeError('الگوی پیامک سفارش در تنظیمات سرور مشخص نشده است.')
        parameters = [
            {'name': 'order_no', 'value': str(order_no)},
            {'name': 'summary', 'value': str(summary)[:140]},
            {'name': 'total', 'value': str(total)},
        ]
        response = requests.post(
            self.VERIFY_URL,
            json={
                'mobile': phone,
                'templateId': int(template_id),
                'parameters': parameters,
            },
            headers={
                'X-API-KEY': settings.SMSIR_API_KEY,
                'Content-Type': 'application/json',
                'Accept': 'application/json',
            },
            timeout=15,
        )
        if not response.ok:
            logger.error('SMS.ir HTTP %s: %s', response.status_code, response.text[:500])
        response.raise_for_status()
        payload = response.json() or {}
        if payload.get('status') not in (1, 100):  # 1 = success in SMS.ir
            raise RuntimeError(f'SMS.ir error: {payload}')
        data = payload.get('data') or {}
        return str(data.get('messageId') or payload.get('id') or '')


class TelegramProvider:
    """Telegram Bot API ``sendMessage`` with the platform bot token."""

    def __init__(self):
        self.base_url = getattr(
            settings, 'TELEGRAM_API_BASE', 'https://api.telegram.org'
        ).rstrip('/')

    def send(self, *, chat_id: str, text: str):
        token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '') or ''
        if not token:
            raise RuntimeError('توکن بات تلگرام در تنظیمات سرور مشخص نشده است.')
        response = requests.post(
            f'{self.base_url}/bot{token}/sendMessage',
            json={
                'chat_id': str(chat_id),
                'text': text,
                'parse_mode': 'HTML',
                'disable_web_page_preview': True,
            },
            timeout=15,
        )
        if not response.ok:
            logger.error('Telegram HTTP %s: %s', response.status_code, response.text[:500])
        response.raise_for_status()
        payload = response.json() or {}
        if not payload.get('ok'):
            raise RuntimeError(f'Telegram error: {payload}')
        return str((payload.get('result') or {}).get('message_id') or '')
