"""Celery tasks for external order notifications.

With ``CELERY_TASK_ALWAYS_EAGER=False`` a worker must be running; tests call
``.apply()`` so they stay independent of the broker.
"""
from celery import shared_task

from .services import notify_order_created, notify_order_status


@shared_task(name='notifications.send_order_notifications')
def send_order_notifications(order_id):
    """Deliver SMS + Telegram alerts for a freshly created order."""
    notify_order_created(order_id)


@shared_task(name='notifications.send_order_status_notification')
def send_order_status_notification(order_id, status):
    """Deliver one operational status message (idempotent per event/channel)."""
    notify_order_status(order_id, status)
