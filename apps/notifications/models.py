"""Audit trail for every external notification attempt (SMS / Telegram).

One row per order + channel. The unique constraint makes Celery retries and
double clicks safe: a channel is never billed or messaged twice for one order.
"""
from django.db import models


class NotificationLog(models.Model):
    class Channel(models.TextChoices):
        SMS = 'sms', 'پیامک'
        TELEGRAM = 'telegram', 'تلگرام'

    class Status(models.TextChoices):
        SENT = 'sent', 'ارسال شد'
        FAILED = 'failed', 'ناموفق'
        SKIPPED = 'skipped', 'ارسال نشد'
        QUOTA_EXCEEDED = 'quota_exceeded', 'سهمیه تمام شده'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE,
        related_name='notification_logs', verbose_name='فروشگاه',
    )
    order = models.ForeignKey(
        'orders.Order', on_delete=models.CASCADE,
        related_name='notification_logs', null=True, blank=True,
        verbose_name='سفارش',
    )
    event = models.CharField('رویداد', max_length=40, default='order.created')
    channel = models.CharField('کانال', max_length=10, choices=Channel.choices)
    recipient = models.CharField('گیرنده', max_length=100, blank=True)
    status = models.CharField('وضعیت', max_length=16, choices=Status.choices, default=Status.SENT)
    provider_id = models.CharField('شناسه ارائهدهنده', max_length=100, blank=True)
    error = models.TextField('خطا', blank=True)
    created_at = models.DateTimeField('زمان', auto_now_add=True)

    class Meta:
        verbose_name = 'لاگ اعلان'
        verbose_name_plural = 'لاگ اعلانها'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['order', 'event', 'channel'],
                name='uniq_order_notification_channel',
            ),
        ]
        indexes = [models.Index(fields=['store', '-created_at'])]

    def __str__(self):
        target = self.order.display_number if self.order_id else self.event
        return f'{self.get_channel_display()} — {target} — {self.get_status_display()}'
