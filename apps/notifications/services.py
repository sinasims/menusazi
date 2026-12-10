"""Build and dispatch order notifications (SMS + Telegram).

The store panel keeps two independent switches and recipient addresses. SMS
uses the platform's SMS.ir panel, so every *successfully sent* message consumes
one credit from the store's current subscription. Each channel is logged
separately; a provider failure never breaks order creation.
"""
import logging
from html import escape

from django.db import transaction

from apps.core.branding import brand_name
from apps.core.utils import fa_int
from apps.orders.models import Order
from apps.subscriptions.services import get_current_subscription

from .models import NotificationLog
from .providers import SmsIrOrderProvider, TelegramProvider

logger = logging.getLogger(__name__)

TYPE_LABELS = dict(Order.OrderType.choices)
PAYMENT_LABELS = dict(Order.PaymentMethod.choices)

# PRD 18 — operational messages for every meaningful order event.
STATUS_EVENTS = {
    'payment.confirmed': ('payment.confirmed', 'پرداخت تأیید شد'),
    Order.Status.ACCEPTED: ('order.accepted', 'سفارش پذیرفته شد'),
    Order.Status.REJECTED: ('order.rejected', 'سفارش رد شد'),
    Order.Status.PREPARING: ('order.preparing', 'آمادهسازی آغاز شد'),
    Order.Status.READY: ('order.ready', 'سفارش آماده تحویل است'),
    Order.Status.COMPLETED: ('order.delivered', 'سفارش تحویل شد'),
    Order.Status.CANCELLED: ('order.cancelled', 'سفارش لغو شد'),
    Order.Status.REFUNDED: ('order.refunded', 'بازپرداخت سفارش ثبت شد'),
}


def build_order_summary(order):
    """Short single-line summary used as the SMS ``summary`` parameter."""
    bits = []
    if order.table_id:
        bits.append(f'میز {order.table.name}')
    else:
        bits.append(TYPE_LABELS.get(order.order_type, order.order_type))
    items = '، '.join(f'{i.product_name} ×{i.quantity}' for i in order.items.all()[:3])
    if items:
        bits.append(items)
    elif order.order_type == Order.OrderType.DELIVERY and order.address:
        bits.append(order.address[:40])
    if order.customer_name:
        bits.append(order.customer_name)
    return ' | '.join(bits)[:140]


def build_status_text(order, label, summary):
    """Short HTML-escaped status message (no sensitive customer details)."""
    return '\n'.join([
        f'🔔 <b>{escape(label)}</b>',
        f'🧾 سفارش <b>#{escape(order.order_no)}</b>',
        f'🏪 {escape(order.store.name)}',
        f'💰 {fa_int(order.total_amount)} تومان',
        f'📋 {escape(summary)}',
    ])


def build_telegram_text(order, summary):
    """HTML-escaped Telegram message (user content is never trusted)."""
    rows = [
        f'🔔 سفارش جدید <b>#{escape(order.order_no)}</b>',
        f'🏪 {escape(order.store.name)}',
        f'🧾 {escape(summary)}',
        f'💰 {fa_int(order.total_amount)} تومان',
        f'💳 {PAYMENT_LABELS.get(order.payment_method, order.payment_method)}',
    ]
    if order.phone:
        rows.append(f'📞 {escape(order.phone)}')
    if order.note:
        rows.append(f'📝 {escape(order.note[:120])}')
    return '\n'.join(rows)


def _log(order, store, channel, status, recipient='', provider_id='', error='',
         event='order.created'):
    values = {
        'recipient': str(recipient or '')[:100],
        'status': status,
        'provider_id': str(provider_id or '')[:100],
        'error': str(error or '')[:500],
    }
    if order is not None:
        log, _ = NotificationLog.objects.update_or_create(
            order=order, event=event, channel=channel,
            defaults={'store': store, **values},
        )
        return log
    return NotificationLog.objects.create(store=store, event='test', channel=channel, **values)


def _already_sent(order, channel, event='order.created'):
    """A successful channel is never billed or messaged twice for one event."""
    return NotificationLog.objects.filter(
        order=order, event=event, channel=channel,
        status=NotificationLog.Status.SENT,
    ).exists()


def _send_telegram(order, store, summary, event='order.created', label=None):
    channel = NotificationLog.Channel.TELEGRAM
    if _already_sent(order, channel, event):
        return
    recipient = store.telegram_chat_id
    if not recipient:
        _log(order, store, channel, NotificationLog.Status.SKIPPED,
             recipient, error='شناسه چت تلگرام تنظیم نشده است.', event=event)
        return
    text = (build_telegram_text(order, summary) if event == 'order.created'
            else build_status_text(order, label or event, summary))
    try:
        provider_id = TelegramProvider().send(chat_id=recipient, text=text)
    except Exception as exc:
        _log(order, store, channel, NotificationLog.Status.FAILED, recipient,
             error=exc, event=event)
        logger.warning('Telegram notification failed (order=%s, %s)', order.pk, event, exc_info=True)
    else:
        _log(order, store, channel, NotificationLog.Status.SENT, recipient,
             provider_id, event=event)


def _send_sms(order, store, summary, event='order.created'):
    channel = NotificationLog.Channel.SMS
    if _already_sent(order, channel, event):
        return
    recipient = store.notification_phone
    if not recipient:
        _log(order, store, channel, NotificationLog.Status.SKIPPED,
             recipient, error='شماره موبایل اعلان تنظیم نشده است.', event=event)
        return

    subscription = get_current_subscription(store)
    if subscription is None:
        _log(order, store, channel, NotificationLog.Status.SKIPPED,
             recipient, error='هیچ اشتراک فعالی برای فروشگاه وجود ندارد.', event=event)
        return
    # Reserve first so two concurrent orders cannot overdraw the same quota.
    # A failed send refunds the credit immediately below.
    if not subscription.reserve_sms_quota():
        _log(order, store, channel, NotificationLog.Status.QUOTA_EXCEEDED,
             recipient, error='سهمیه پیامک اشتراک تمام شده است.', event=event)
        return
    sms_summary = (summary if event == 'order.created'
                   else f'{dict(STATUS_EVENTS.values()).get(event, event)} | {summary}'[:140])
    try:
        provider_id = SmsIrOrderProvider().send(
            phone=recipient,
            order_no=order.order_no,
            summary=sms_summary,
            total=fa_int(order.total_amount),
        )
    except Exception as exc:
        subscription.refund_sms_quota()
        _log(order, store, channel, NotificationLog.Status.FAILED, recipient,
             error=exc, event=event)
        logger.warning('SMS notification failed (order=%s, %s)', order.pk, event, exc_info=True)
    else:
        _log(order, store, channel, NotificationLog.Status.SENT, recipient,
             provider_id, event=event)


def _notify_order_created(order_id):
    order = (
        Order.objects.select_related('store', 'table')
        .prefetch_related('items')
        .filter(pk=order_id)
        .first()
    )
    if order is None:
        return
    store = order.store
    if not (store.sms_notifications_enabled or store.telegram_notifications_enabled):
        return
    summary = build_order_summary(order)
    # Telegram has no per-message cost — send it first and independently.
    if store.telegram_notifications_enabled:
        _send_telegram(order, store, summary)
    if store.sms_notifications_enabled:
        _send_sms(order, store, summary)


def notify_order_created(order_id):
    """Public, exception-safe entry point (never breaks the order flow)."""
    try:
        _notify_order_created(order_id)
    except Exception:
        logger.exception('Order notification dispatch failed (order=%s)', order_id)


def notify_order_status(order_id, status):
    """Send the operational SMS/Telegram message for a lifecycle change."""
    mapping = STATUS_EVENTS.get(status)
    if not mapping:
        return
    event, label = mapping
    try:
        order = (
            Order.objects.select_related('store', 'table')
            .prefetch_related('items').filter(pk=order_id).first()
        )
        if order is None:
            return
        store = order.store
        if not (store.sms_notifications_enabled or store.telegram_notifications_enabled):
            return
        summary = f'{label} · {order.customer_name}'
        if store.telegram_notifications_enabled:
            _send_telegram(order, store, summary, event=event, label=label)
        if store.sms_notifications_enabled:
            _send_sms(order, store, summary, event=event)
    except Exception:
        logger.exception('Status notification dispatch failed (order=%s, %s)', order_id, status)


def queue_order_status_notifications(order, status):
    """Schedule a status message after the status-change transaction commits."""

    def dispatch():
        try:
            from .tasks import send_order_status_notification

            send_order_status_notification.delay(order.pk, status)
        except Exception:
            logger.warning('Celery is unavailable; sending status notification inline',
                           exc_info=True)
            notify_order_status(order.pk, status)

    transaction.on_commit(dispatch)


def queue_order_notifications(order):
    """Schedule delivery after the order transaction commits."""

    def dispatch():
        try:
            from .tasks import send_order_notifications

            send_order_notifications.delay(order.pk)
        except Exception:
            logger.warning('Celery is unavailable; sending notifications inline', exc_info=True)
            notify_order_created(order.pk)

    transaction.on_commit(dispatch)


def send_test_notification(store, channel):
    """Send a test message from the settings page. Returns ``(ok, message)``."""
    if channel == NotificationLog.Channel.SMS:
        if not store.notification_phone:
            return False, 'ابتدا شماره موبایل اعلان را وارد کنید.'
        subscription = get_current_subscription(store)
        if subscription is None:
            return False, 'هیچ اشتراک فعالی برای ارسال پیامک یافت نشد.'
        if not subscription.reserve_sms_quota():
            return False, 'سهمیه پیامک اشتراک تمام شده است.'
        try:
            provider_id = SmsIrOrderProvider().send(
                phone=store.notification_phone,
                order_no='TEST',
                summary=f'ارسال آزمایشی {brand_name()}',
                total='0',
            )
        except Exception as exc:
            subscription.refund_sms_quota()
            return False, f'ارسال ناموفق بود: {exc}'
        _log(None, store, channel, NotificationLog.Status.SENT,
             store.notification_phone, provider_id)
        return True, 'پیامک آزمایشی ارسال شد (یک سهمیه از اشتراک کسر گردید).'

    if not store.telegram_chat_id:
        return False, 'ابتدا شناسه چت تلگرام را وارد کنید.'
    try:
        provider_id = TelegramProvider().send(
            chat_id=store.telegram_chat_id,
            text=f'🔔 <b>{brand_name()}</b>\nارسال آزمایشی اعلان تلگرام با موفقیت انجام شد.',
        )
    except Exception as exc:
        return False, f'ارسال ناموفق بود: {exc}'
    _log(None, store, channel, NotificationLog.Status.SENT,
         store.telegram_chat_id, provider_id)
    return True, 'پیام تلگرام آزمایشی ارسال شد.'
