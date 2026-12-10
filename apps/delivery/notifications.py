"""Publish courier-scoped delivery events to WebSocket groups.

A courier only ever receives events for deliveries assigned to their own
profile. Payloads stay minimal: no phone, address, note or other customer
details travel through the channel layer.
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from apps.dashboard.ws_patches import delivery_patch

logger = logging.getLogger(__name__)


def courier_group(courier_or_id):
    """Return the private channel group for one courier profile."""
    courier_id = getattr(courier_or_id, 'pk', courier_or_id)
    return f'courier_{courier_id}_deliveries'


def publish_courier_event(courier, event_type, delivery=None, **extra):
    """Broadcast a delivery event after commit; never break the write path."""

    def send():
        payload = {'type': event_type}
        if delivery is not None:
            payload.update({
                'delivery_id': delivery.pk,
                'order_id': delivery.order_id,
                'order_no': delivery.order.display_number,
                'status': delivery.status,
                'store': delivery.store.slug if delivery.store_id else '',
            })
            payload.update(delivery_patch(delivery))
        payload.update(extra)
        try:
            async_to_sync(get_channel_layer().group_send)(
                courier_group(courier),
                {'type': 'courier.event', 'payload': payload},
            )
        except Exception:
            logger.warning('Courier live event %s could not be broadcast', event_type,
                           exc_info=True)

    transaction.on_commit(send)
