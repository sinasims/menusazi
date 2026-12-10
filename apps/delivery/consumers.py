"""WebSocket consumer for live delivery events, scoped to one courier profile."""
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.dashboard.ws_patches import delivery_patch
from apps.tenants.models import Store

from .models import Courier, Delivery
from .notifications import courier_group


@database_sync_to_async
def _snapshot(courier):
    """Latest PII-free delivery patches for this courier's reconnect."""
    # Include terminal/reassigned rows too: the client uses ``courier_visible``
    # to drop stale cards instead of leaving them in the DOM after reconnect.
    candidates = (
        Delivery.objects.filter(store=courier.store, courier=courier)
        .select_related('order', 'courier')
        .order_by('-assigned_at', '-pk')[:20]
    )
    return {'deliveries': [delivery_patch(item) for item in candidates]}


@database_sync_to_async
def _authorized_courier(user, store_slug):
    """Return the active courier profile for this user and this store only."""
    if not user or not user.is_authenticated:
        return None
    return (
        Courier.objects
        .filter(user=user, is_active=True, store__slug=store_slug,
                store__status=Store.Status.ACTIVE)
        .select_related('store')
        .first()
    )


class CourierDeliveriesConsumer(AsyncJsonWebsocketConsumer):
    """Read-only, courier-scoped channel for the standalone /courier/ page."""

    async def connect(self):
        store_slug = self.scope['url_route']['kwargs']['store_slug']
        courier = await _authorized_courier(self.scope.get('user'), store_slug)
        if courier is None:
            await self.close(code=4403)
            return
        self.group_name = courier_group(courier)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json({
            'type': 'live.connected', 'store': courier.store.slug,
        })
        await self.send_json({
            'type': 'live.snapshot', **await _snapshot(courier),
        })

    async def disconnect(self, code):
        group_name = getattr(self, 'group_name', None)
        if group_name:
            await self.channel_layer.group_discard(group_name, self.channel_name)

    async def courier_event(self, event):
        await self.send_json(event['payload'])

    async def receive_json(self, content, **kwargs):
        if isinstance(content, dict) and content.get('type') == 'ping':
            await self.send_json({'type': 'pong'})
