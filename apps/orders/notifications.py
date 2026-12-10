"""Publish tenant-scoped order events to WebSocket groups.

Events are broadcast from ``transaction.on_commit`` so a rolled-back order
never produces a live notification. A Redis failure is logged but swallowed:
the database stays the source of truth and each socket catches up through
its ``live.snapshot`` frame on reconnect.
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from apps.dashboard.ws_patches import order_patch, reservation_patch

logger = logging.getLogger(__name__)


def store_group(store_or_id):
    """Return the channel-group name for one store (never shared across tenants)."""
    store_id = getattr(store_or_id, 'pk', store_or_id)
    return f'store_{store_id}_orders'


def publish_order_event(store, event_type, order=None, **extra):
    """Broadcast a minimal, non-sensitive order event after commit."""

    def send():
        payload = {
            'type': event_type,
            'store': getattr(store, 'slug', ''),
        }
        if order is not None:
            payload.update({
                'order_id': order.pk,
                'order_no': order.display_number,
                'order_type': order.order_type,
                'status': order.status,
                'payment_status': order.payment_status,
                'total': int(order.total_amount),
                'created_at': order.created_at.isoformat() if order.created_at else None,
            })
            payload.update(order_patch(order))
        payload.update(extra)
        try:
            async_to_sync(get_channel_layer().group_send)(
                store_group(store), {'type': 'store.event', 'payload': payload},
            )
        except Exception:
            logger.warning('Live event %s could not be broadcast', event_type, exc_info=True)

    transaction.on_commit(send)


def publish_reservation_event(store, event_type, reservation=None, **extra):
    """Broadcast a minimal reservation event after commit (no phone or note)."""

    def send():
        payload = {
            'type': event_type,
            'store': getattr(store, 'slug', ''),
        }
        if reservation is not None:
            payload.update({
                'reservation_id': reservation.pk,
                'customer_name': reservation.customer_name,
                'reserve_date': reservation.reserve_date.isoformat() if reservation.reserve_date else None,
                'reserve_time': reservation.reserve_time.strftime('%H:%M') if reservation.reserve_time else None,
                'party_size': reservation.party_size,
                'table_name': reservation.table.name if reservation.table_id else '',
                'status': reservation.status,
                'created_at': reservation.created_at.isoformat() if reservation.created_at else None,
            })
            payload.update(reservation_patch(reservation))
        payload.update(extra)
        try:
            async_to_sync(get_channel_layer().group_send)(
                store_group(store), {'type': 'store.event', 'payload': payload},
            )
        except Exception:
            logger.warning('Live event %s could not be broadcast', event_type, exc_info=True)

    transaction.on_commit(send)
