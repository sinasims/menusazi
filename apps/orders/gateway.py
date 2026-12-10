"""Per-store ZarinPal client.

A store may use its own merchant ID / mode; blank values fall back to the
platform-wide .env settings so the current sandbox keeps working.
"""
from django.conf import settings

from apps.subscriptions.gateway import ZarinPalClient

from .models import StoreOrderSettings


class StoreZarinPalClient(ZarinPalClient):
    def __init__(self, store):
        cfg = StoreOrderSettings.get_for_store(store)
        mode = cfg.gateway_mode or settings.ZARRINPAL_MODE
        super().__init__(mode=mode)
        self.merchant_id = cfg.merchant_id or settings.ZARRINPAL_MERCHANT_ID
