"""Verification suite for SMS + Telegram order notifications.

All external providers are mocked — no real SMS or Telegram message is sent
and no SMS credit is permanently consumed.
"""
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.notifications.models import NotificationLog  # noqa: E402
from apps.notifications.services import notify_order_created, send_test_notification  # noqa: E402
from apps.orders.models import Order  # noqa: E402
from apps.subscriptions.services import get_current_subscription  # noqa: E402
from apps.tenants.forms import NotificationSettingsForm  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:56} {detail}')


store = Store.objects.get(slug='cafe')
subscription = get_current_subscription(store)
SubscriptionModel = type(subscription)
order = Order.objects.filter(store=store).order_by('-pk').first()

original = {
    'sms_enabled': store.sms_notifications_enabled,
    'sms_phone': store.notification_phone,
    'tg_enabled': store.telegram_notifications_enabled,
    'tg_chat': store.telegram_chat_id,
    'granted': subscription.sms_quota_granted,
    'used': subscription.sms_quota_used,
}
check('demo store and order exist', bool(store and order), f'{store.slug} / {order.pk}')
check('subscription has an SMS quota', subscription.sms_quota_total > 0,
      str(subscription.sms_quota_total))

# --------------------------------------------------------------------------- #
# Settings form
# --------------------------------------------------------------------------- #
form = NotificationSettingsForm({
    'sms_notifications_enabled': 'on',
    'notification_phone': '',
}, instance=store)
check('form blocks SMS without phone', not form.is_valid() and 'notification_phone' in form.errors)

form = NotificationSettingsForm({
    'telegram_notifications_enabled': 'on',
    'telegram_chat_id': '',
}, instance=store)
check('form blocks Telegram without chat ID', not form.is_valid() and 'telegram_chat_id' in form.errors)

form = NotificationSettingsForm({
    'sms_notifications_enabled': 'on',
    'notification_phone': '۰۹۱۲۱۲۳۴۵۶۷',  # Persian digits
    'telegram_notifications_enabled': 'on',
    'telegram_chat_id': '-100123456789',
}, instance=store)
check('form accepts Persian digits and channel ID', form.is_valid(), str(dict(form.errors)))
if form.is_valid():
    check('form normalizes phone to ASCII', form.cleaned_data['notification_phone'] == '09121234567')

try:
    # ----------------------------------------------------------------------- #
    # Successful delivery + quota
    # ----------------------------------------------------------------------- #
    NotificationLog.objects.filter(order=order).delete()
    store.sms_notifications_enabled = True
    store.notification_phone = '09121234567'
    store.telegram_notifications_enabled = True
    store.telegram_chat_id = '123456789'
    store.save(update_fields=[
        'sms_notifications_enabled', 'notification_phone',
        'telegram_notifications_enabled', 'telegram_chat_id',
    ])

    SubscriptionModel = type(subscription)
    used_before = subscription.sms_quota_used
    with patch('apps.notifications.services.SmsIrOrderProvider.send', return_value='sms-1') as sms, \
            patch('apps.notifications.services.TelegramProvider.send', return_value='42') as telegram:
        notify_order_created(order.pk)

    check('SMS provider called once', sms.call_count == 1, f'{sms.call_count}')
    check('Telegram provider called once', telegram.call_count == 1, f'{telegram.call_count}')
    check('SMS template values are passed', sms.call_args.kwargs.get('order_no') == order.order_no)
    subscription.refresh_from_db()
    check('one SMS credit consumed', subscription.sms_quota_used == used_before + 1,
          f'{used_before} -> {subscription.sms_quota_used}')
    logs = NotificationLog.objects.filter(order=order, status=NotificationLog.Status.SENT)
    check('both channels logged as sent', logs.count() == 2, f'{logs.count()}')

    # ----------------------------------------------------------------------- #
    # Retries must never double-send or double-charge
    # ----------------------------------------------------------------------- #
    with patch('apps.notifications.services.SmsIrOrderProvider.send') as sms, \
            patch('apps.notifications.services.TelegramProvider.send') as telegram:
        notify_order_created(order.pk)
    subscription.refresh_from_db()
    check('retry does not call providers', sms.call_count == 0 and telegram.call_count == 0)
    check('retry does not consume another credit', subscription.sms_quota_used == used_before + 1)
    check('retry does not duplicate logs',
          NotificationLog.objects.filter(order=order).count() == 2)

    # ----------------------------------------------------------------------- #
    # Failed SMS refunds its credit; Telegram is independent
    # ----------------------------------------------------------------------- #
    NotificationLog.objects.filter(order=order).delete()
    used_before = subscription.sms_quota_used
    with patch('apps.notifications.services.SmsIrOrderProvider.send',
               side_effect=RuntimeError('sms down')), \
            patch('apps.notifications.services.TelegramProvider.send', return_value='43'):
        notify_order_created(order.pk)
    subscription.refresh_from_db()
    check('failed SMS is refunded', subscription.sms_quota_used == used_before)
    check('failed SMS is logged', NotificationLog.objects.filter(
        order=order, channel='sms', status=NotificationLog.Status.FAILED).exists())
    check('Telegram still delivered when SMS fails', NotificationLog.objects.filter(
        order=order, channel='telegram', status=NotificationLog.Status.SENT).exists())

    # ----------------------------------------------------------------------- #
    # Quota exhaustion blocks only SMS
    # ----------------------------------------------------------------------- #
    NotificationLog.objects.filter(order=order).delete()
    SubscriptionModel.objects.filter(pk=subscription.pk).update(
        sms_quota_granted=subscription.sms_quota_used,
    )
    subscription.refresh_from_db()
    with patch('apps.notifications.services.SmsIrOrderProvider.send') as sms, \
            patch('apps.notifications.services.TelegramProvider.send', return_value='44'):
        notify_order_created(order.pk)
    check('exhausted quota prevents SMS call', sms.call_count == 0)
    check('exhausted quota is logged', NotificationLog.objects.filter(
        order=order, channel='sms', status=NotificationLog.Status.QUOTA_EXCEEDED).exists())
    check('Telegram unaffected by exhausted quota', NotificationLog.objects.filter(
        order=order, channel='telegram', status=NotificationLog.Status.SENT).exists())
    SubscriptionModel.objects.filter(pk=subscription.pk).update(sms_quota_granted=original['granted'])
    subscription.refresh_from_db()

    # ----------------------------------------------------------------------- #
    # Switches really disable delivery
    # ----------------------------------------------------------------------- #
    NotificationLog.objects.filter(order=order).delete()
    store.sms_notifications_enabled = False
    store.telegram_notifications_enabled = False
    store.save(update_fields=['sms_notifications_enabled', 'telegram_notifications_enabled'])
    with patch('apps.notifications.services.SmsIrOrderProvider.send') as sms, \
            patch('apps.notifications.services.TelegramProvider.send') as telegram:
        notify_order_created(order.pk)
    check('disabled switches stop both channels', sms.call_count == 0 and telegram.call_count == 0)
    check('disabled switches create no logs', not NotificationLog.objects.filter(order=order).exists())

    store.sms_notifications_enabled = True
    store.telegram_notifications_enabled = True
    store.save(update_fields=['sms_notifications_enabled', 'telegram_notifications_enabled'])

    # ----------------------------------------------------------------------- #
    # Dashboard page + test buttons
    # ----------------------------------------------------------------------- #
    owner = User.objects.filter(
        store_memberships__store=store,
        store_memberships__role='owner',
    ).first()
    check('demo owner exists', bool(owner))
    if owner:
        client = Client()
        client.force_login(owner)
        url = reverse('notification_settings')
        response = client.get(url)
        check('notification settings page loads', response.status_code == 200,
              str(response.status_code))
        check('page shows both switches', b'sms_notifications_enabled' in response.content
              and b'telegram_notifications_enabled' in response.content)

        response = client.post(url, {
            'sms_notifications_enabled': 'on',
            'notification_phone': '09121234567',
            'telegram_notifications_enabled': 'on',
            'telegram_chat_id': '123456789',
        })
        check('settings save redirects', response.status_code == 302, str(response.status_code))
        store.refresh_from_db()
        check('settings persisted both switches', store.sms_notifications_enabled
              and store.telegram_notifications_enabled)

        used_before = subscription.sms_quota_used
        with patch('apps.notifications.services.SmsIrOrderProvider.send', return_value='test-1'):
            response = client.post(url, {'action': 'test_sms'})
        subscription.refresh_from_db()
        check('SMS test button sends', response.status_code == 302)
        check('SMS test consumes one credit', subscription.sms_quota_used == used_before + 1)

        with patch('apps.notifications.services.TelegramProvider.send', return_value='99'):
            response = client.post(url, {'action': 'test_telegram'})
        check('Telegram test button sends', response.status_code == 302)
        check('test logs are recorded',
              NotificationLog.objects.filter(event='test', channel='sms').exists()
              and NotificationLog.objects.filter(event='test', channel='telegram').exists())

    # ----------------------------------------------------------------------- #
    # Restore demo state
    # ----------------------------------------------------------------------- #
finally:
    NotificationLog.objects.filter(order=order).delete()
    NotificationLog.objects.filter(event='test', store=store).delete()
    SubscriptionModel = type(subscription)
    SubscriptionModel.objects.filter(pk=subscription.pk).update(
        sms_quota_granted=original['granted'], sms_quota_used=original['used'],
    )
    store.refresh_from_db()
    store.sms_notifications_enabled = original['sms_enabled']
    store.notification_phone = original['sms_phone']
    store.telegram_notifications_enabled = original['tg_enabled']
    store.telegram_chat_id = original['tg_chat']
    store.save(update_fields=[
        'sms_notifications_enabled', 'notification_phone',
        'telegram_notifications_enabled', 'telegram_chat_id',
    ])
    subscription.refresh_from_db()
    check('demo quota restored', subscription.sms_quota_used == original['used'],
          f'{subscription.sms_quota_used}/{subscription.sms_quota_granted}')
    check('demo notification settings restored',
          store.sms_notifications_enabled == original['sms_enabled']
          and store.telegram_notifications_enabled == original['tg_enabled'])

passed = sum(results)
print(f'\n{passed}/{len(results)} checks passed')
sys.exit(0 if passed == len(results) else 1)
