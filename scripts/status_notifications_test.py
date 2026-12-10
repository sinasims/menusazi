"""PRD 18 — operational messages for order lifecycle (rolled back)."""
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402

from apps.notifications.models import NotificationLog  # noqa: E402
from apps.notifications.services import (  # noqa: E402
    STATUS_EVENTS,
    notify_order_status,
    queue_order_status_notifications,
)
from apps.notifications.tasks import send_order_status_notification  # noqa: E402
from apps.orders.models import Order  # noqa: E402
from apps.subscriptions.services import get_current_subscription  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        order = Order.objects.filter(store=store).order_by('-pk').first()
        subscription = get_current_subscription(store)
        original = (
            store.sms_notifications_enabled, store.notification_phone,
            store.telegram_notifications_enabled, store.telegram_chat_id,
            subscription.sms_quota_used,
        )
        store.sms_notifications_enabled = True
        store.notification_phone = '09121234567'
        store.telegram_notifications_enabled = True
        store.telegram_chat_id = '123456789'
        store.save(update_fields=[
            'sms_notifications_enabled', 'notification_phone',
            'telegram_notifications_enabled', 'telegram_chat_id',
        ])
        NotificationLog.objects.filter(order=order).delete()

        with patch('apps.notifications.services.SmsIrOrderProvider.send',
                   return_value='sms-status') as sms, \
                patch('apps.notifications.services.TelegramProvider.send',
                      return_value='42') as tg:
            notify_order_status(order.pk, Order.Status.ACCEPTED)
            notify_order_status(order.pk, Order.Status.ACCEPTED)
        check('status message sent once per channel', sms.call_count == 1 and tg.call_count == 1,
              f'sms={sms.call_count}, tg={tg.call_count}')
        check('status event stored separately from created',
              NotificationLog.objects.filter(order=order, event='order.accepted').count() == 2)

        with patch('apps.notifications.services.SmsIrOrderProvider.send',
                   return_value='sms-status-2') as sms, \
                patch('apps.notifications.services.TelegramProvider.send',
                      return_value='43') as tg:
            notify_order_status(order.pk, Order.Status.READY)
        check('different event sends a new message', sms.call_count == 1 and tg.call_count == 1)
        check('both events are logged',
              set(NotificationLog.objects.filter(order=order).values_list('event', flat=True))
              == {'order.accepted', 'order.ready'})
        subscription.refresh_from_db()
        check('each SMS event consumes one credit',
              subscription.sms_quota_used == original[4] + 2,
              f'{original[4]} -> {subscription.sms_quota_used}')

        # Unknown statuses are ignored instead of sending a meaningless text.
        with patch('apps.notifications.services.SmsIrOrderProvider.send') as sms:
            notify_order_status(order.pk, 'not-a-status')
        check('unknown status ignored', sms.call_count == 0)

        # Celery task is callable synchronously (worker-independent).
        with patch('apps.notifications.services.TelegramProvider.send',
                   return_value='44') as tg, \
                patch('apps.notifications.services.SmsIrOrderProvider.send',
                      return_value='sms-status-3'):
            send_order_status_notification.apply(args=(order.pk, Order.Status.PREPARING))
        check('Celery status task works', tg.call_count == 1)

        # on_commit wrapper is installed on status changes but safe to call.
        result = queue_order_status_notifications(order, Order.Status.COMPLETED)
        check('on_commit hook registers safely', result is None)

        # Restore everything (the surrounding transaction is rolled back too).
        check('all PRD status events mapped', len(STATUS_EVENTS) == 8, str(len(STATUS_EVENTS)))
        raise Rollback()


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
