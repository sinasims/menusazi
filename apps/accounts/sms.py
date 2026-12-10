"""Pluggable SMS providers (console during development, SMS.ir in production).

The provider is selected with the ``SMS_PROVIDER`` setting. Adding a new
provider only requires a new class here — no business code changes.
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger('apps.accounts.sms')


class ConsoleSmsProvider:
    """Prints the OTP to the log; returns it so dev UIs can show it."""

    def send_otp(self, phone: str, code: str, purpose: str):
        logger.info('[DEV OTP] phone=%s purpose=%s code=%s', phone, purpose, code)
        return code


class SmsIrProvider:
    """SMS.ir send API — requires SMSIR_API_KEY and an approved template."""

    SEND_URL = 'https://api.sms.ir/v1/send'

    def send_otp(self, phone: str, code: str, purpose: str):
        text = (getattr(settings, 'SMSIR_TEMPLATE_TEXT', '') or '{code}').format(code=code)
        response = requests.post(
            self.SEND_URL,
            json={
                'from': getattr(settings, 'SMSIR_SENDER', '') or None,
                'to': phone,
                'text': text,
            },
            headers={'X-API-KEY': settings.SMSIR_API_KEY},
            timeout=15,
        )
        if not response.ok:
            logger.error('SMS.ir HTTP %s: %s', response.status_code, response.text[:500])
        response.raise_for_status()
        payload = response.json()
        if payload.get('status') not in (1, 100):  # 1 = success in SMS.ir
            raise RuntimeError(f'SMS.ir error: {payload}')
        logger.info('OTP sent via SMS.ir to %s (id=%s)', phone, payload.get('id'))
        return None


class SmsIrTemplateProvider:
    """SMS.ir verification API using a pre-approved OTP template.

    Endpoint: POST /v1/send/verify with ``mobile``, ``templateId`` and a
    ``parameters`` list. Credentials come from settings/.env, never from code.
    """

    VERIFY_URL = 'https://api.sms.ir/v1/send/verify'

    def send_otp(self, phone: str, code: str, purpose: str):
        template_id = str(getattr(settings, 'SMSIR_TEMPLATE_ID', '') or '').strip()
        if not settings.SMSIR_API_KEY or not template_id.isdigit():
            raise RuntimeError('SMS.ir template is not configured (API key / template ID).')
        parameter = getattr(settings, 'SMSIR_OTP_PARAM', '') or 'code'
        response = requests.post(
            self.VERIFY_URL,
            json={
                'mobile': phone,
                'templateId': int(template_id),
                'parameters': [{'name': parameter, 'value': code}],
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
            raise RuntimeError(f'SMS.ir template error: {payload}')
        logger.info('OTP sent via SMS.ir template to %s', phone)
        return None


def get_provider():
    if settings.SMS_PROVIDER == 'smsir_template':
        template_id = str(getattr(settings, 'SMSIR_TEMPLATE_ID', '') or '').strip()
        if settings.SMSIR_API_KEY and template_id.isdigit():
            return SmsIrTemplateProvider()
        logger.warning('SMS.ir template provider is not configured; falling back to console OTP.')
    if settings.SMS_PROVIDER == 'smsir':
        return SmsIrProvider()
    return ConsoleSmsProvider()


def send_otp(phone: str, code: str, purpose: str):
    """Dispatch an OTP message; returns the code when the provider exposes it."""
    return get_provider().send_otp(phone, code, purpose)
