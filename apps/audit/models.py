from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Append-only trail of sensitive financial / managerial actions (PRD 26)."""

    store = models.ForeignKey(
        'tenants.Store',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='audit_logs',
        verbose_name='فروشگاه',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='audit_entries',
        verbose_name='کاربر',
    )
    action = models.CharField('عملیات', max_length=100)
    object_type = models.CharField('نوع شیء', max_length=100, blank=True)
    object_id = models.CharField('شناسه شیء', max_length=64, blank=True)
    ip = models.GenericIPAddressField('IP', null=True, blank=True)
    data = models.JSONField('جزئیات', default=dict, blank=True)
    created_at = models.DateTimeField('تاریخ ثبت', auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'گزارش رویداد'
        verbose_name_plural = 'گزارش رویدادها'
        indexes = [
            models.Index(fields=['store', '-created_at']),
            models.Index(fields=['action', '-created_at']),
        ]

    def __str__(self):
        return f'{self.action} @ {self.created_at:%Y-%m-%d %H:%M}'
