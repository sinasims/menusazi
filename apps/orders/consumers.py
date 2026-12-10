"""WebSocket consumer for live order events in one store's panel."""
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.dashboard.ws_patches import order_patch, reservation_patch
from apps.tenants.models import Store, StoreMembership

from .models import Order, Reservation
from .notifications import store_group


@database_sync_to_async
def _snapshot(store_id):
    """Latest PII-free patches so a reconnecting panel catches up over WS."""
    orders = list(Order.objects.filter(store_id=store_id).order_by('-pk')[:20])
    reservations = list(
        Reservation.objects.filter(store_id=store_id).order_by('-pk')[:10]
    )
    return {
        'orders': [order_patch(order) for order in orders],
        'reservations': [reservation_patch(item) for item in reservations],
    }


@database_sync_to_async
def _authorized_store(user, store_slug):
    """Return the store only for an active member of that exact store."""
    if not user or not user.is_authenticated:
        return None
    store = Store.objects.filter(slug=store_slug).first()
    if store is None or store.status == Store.Status.ARCHIVED:
        return None
    membership = store.memberships.filter(
        user=user,
        status=StoreMembership.Status.ACTIVE,
        role__in=[
            StoreMembership.Role.OWNER,
            StoreMembership.Role.MANAGER,
            StoreMembership.Role.STAFF,
            StoreMembership.Role.KITCHEN,
            StoreMembership.Role.CASHIER,
            StoreMembership.Role.WAITER,
        ],
    ).first()
    return store if membership else None


class StoreOrdersConsumer(AsyncJsonWebsocketConsumer):
    """Read-only, tenant-scoped channel for the store panel."""

    async def connect(self):
        store_slug = self.scope['url_route']['kwargs']['store_slug']
        store = await _authorized_store(self.scope.get('user'), store_slug)
        if store is None:
            await self.close(code=4403)
            return
        self.group_name = store_group(store)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json({'type': 'live.connected', 'store': store.slug})
        await self.send_json({'type': 'live.snapshot', **await _snapshot(store.pk)})

    async def disconnect(self, code):
        group_name = getattr(self, 'group_name', None)
        if group_name:
            await self.channel_layer.group_discard(group_name, self.channel_name)

    async def store_event(self, event):
        await self.send_json(event['payload'])

    async def receive_json(self, content, **kwargs):
        if isinstance(content, dict) and content.get('type') == 'ping':
            await self.send_json({'type': 'pong'})
