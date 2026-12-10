"""WebSocket routing — tenant-scoped live order + courier events (PRD section 17)."""
from django.urls import re_path

from apps.delivery.consumers import CourierDeliveriesConsumer
from apps.orders.consumers import StoreOrdersConsumer

websocket_urlpatterns = [
    re_path(r'^ws/store/(?P<store_slug>[-\w]+)/orders/$', StoreOrdersConsumer.as_asgi()),
    re_path(r'^ws/courier/(?P<store_slug>[-\w]+)/$', CourierDeliveriesConsumer.as_asgi()),
]
