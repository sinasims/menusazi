"""ZarinPal gateway client (v4 REST API).

Docs: https://docs.zarinpal.com/paymentGateway/
- Sandbox: swap ``payment.zarinpal.com`` with ``sandbox.zarinpal.com`` and use
  any UUID as merchant_id (sandbox authorities start with ``S``).
- ``verify`` returns code 100 the first time and 101 on repeats — BOTH mean
  the payment is verified.
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger('apps.subscriptions.gateway')

PRODUCTION_HOST = 'payment.zarinpal.com'
SANDBOX_HOST = 'sandbox.zarinpal.com'

# Codes returned by verify.json that mean "payment is good".
SUCCESS_CODES = (100, 101)

# The gateway's own "this authority was never paid" answers. They arrive as an
# HTTP error (sandbox: 401 + code -51), but they are a DEFINITIVE negative —
# not a lost connection — so callers may treat them as "not paid".
NOT_PAID_CODES = (-51,)


class GatewayError(Exception):
    """Gateway rejected the request or was unreachable."""

    def __init__(self, message, code=None, payload=None):
        super().__init__(message)
        self.code = code
        self.payload = payload or {}


class ZarinPalClient:
    def __init__(self, mode: str | None = None):
        self.mode = mode or settings.ZARRINPAL_MODE
        self.host = SANDBOX_HOST if self.mode == 'sandbox' else PRODUCTION_HOST
        self.merchant_id = settings.ZARRINPAL_MERCHANT_ID

    # ------------------------------------------------------------------ #
    @property
    def _base(self):
        return f'https://{self.host}/pg/v4/payment'

    def start_url(self, authority: str) -> str:
        return f'https://{self.host}/pg/StartPay/{authority}'

    # ------------------------------------------------------------------ #
    def request_payment(self, *, amount: int, callback_url: str, description: str,
                        mobile: str = '', order_id: str = '') -> dict:
        """Create a payment authority. Amount is in Toman (currency=IRT)."""
        payload = {
            'merchant_id': self.merchant_id,
            'amount': int(amount),
            'currency': 'IRT',
            'description': description,
            'callback_url': callback_url,
        }
        if mobile:
            payload['metadata'] = {'mobile': mobile}
        if order_id:
            payload.setdefault('metadata', {})['order_id'] = order_id

        data = self._post('request.json', payload)
        code = data.get('code')
        authority = data.get('authority')
        if code != 100 or not authority:
            raise GatewayError(
                data.get('message') or 'درگاه پرداخت درخواست را نپذیرفت.',
                code=code, payload=data,
            )
        return {'authority': authority, 'code': code, 'fee': data.get('fee')}

    def verify(self, *, amount: int, authority: str) -> dict:
        """Server-side verification — the only proof of payment (PRD 12.3)."""
        payload = {
            'merchant_id': self.merchant_id,
            'amount': int(amount),
            'authority': authority,
            'currency': 'IRT',
        }
        try:
            data = self._post('verify.json', payload)
        except GatewayError as exc:
            if exc.code in NOT_PAID_CODES:
                # Definitive "never paid" answer — the sandbox wraps it in an
                # HTTP 401, but it is a real result, not a lost connection.
                return {
                    'code': exc.code,
                    'ok': False,
                    'ref_id': None,
                    'card_pan': '',
                    'message': str(exc),
                    'raw': exc.payload or {},
                }
            raise
        code = data.get('code')
        return {
            'code': code,
            'ok': code in SUCCESS_CODES,
            'ref_id': data.get('ref_id'),
            'card_pan': data.get('card_pan', ''),
            'message': data.get('message', ''),
            'raw': data,
        }

    # ------------------------------------------------------------------ #
    def _post(self, path: str, payload: dict) -> dict:
        url = f'{self._base}/{path}'
        try:
            response = requests.post(url, json=payload, timeout=20)
        except requests.RequestException as exc:
            logger.warning('ZarinPal unreachable (%s): %s', path, exc)
            raise GatewayError('ارتباط با درگاه پرداخت برقرار نشد؛ لطفاً دوباره تلاش کنید.') from exc

        # Read the body FIRST: the sandbox answers "not paid" with HTTP 401 +
        # a JSON error, and raising on status alone would misread a definitive
        # result as a network failure (orders would then never be released).
        try:
            body = response.json()
        except ValueError:
            logger.warning('ZarinPal unreachable (%s): HTTP %s non-JSON', path, response.status_code)
            raise GatewayError('ارتباط با درگاه پرداخت برقرار نشد؛ لطفاً دوباره تلاش کنید.')

        errors = body.get('errors') or []
        if isinstance(errors, dict):
            errors = [errors]  # sandbox wraps errors in an object, not a list
        if errors:
            message = errors[0].get('message') or 'خطای درگاه پرداخت'
            code = errors[0].get('code')
            logger.info('ZarinPal error on %s: code=%s message=%s', path, code, message)
            raise GatewayError(message, code=code, payload=body)

        if response.status_code >= 400:
            logger.warning('ZarinPal HTTP %s on %s: %s', path, response.status_code, response.text[:300])
            raise GatewayError('پاسخ نامعتبر از درگاه پرداخت دریافت شد.')

        return body.get('data') or {}
