"""Usage accounting for the offline assistant (PRD 20.3).

The assistant never changes business data: this is the only model it writes to.
Daily limits are per store + user, counted in Asia/Tehran local days.
"""
from django.conf import settings
from django.db import models


class AssistantUsage(models.Model):
    class Scope(models.TextChoices):
        CUSTOMER = 'customer', 'دستیار مشتری'
        MANAGER = 'manager', 'دستیار مدیر'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='assistant_usage',
        verbose_name='فروشگاه',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='assistant_usage', verbose_name='کاربر',
    )
    scope = models.CharField('حوزه', max_length=10, choices=Scope.choices)
    query = models.TextField('پرسش', blank=True)
    created_at = models.DateTimeField('زمان استفاده', auto_now_add=True)

    class Meta:
        verbose_name = 'مصرف دستیار'
        verbose_name_plural = 'مصرف دستیار'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['store', 'user', 'created_at'])]

    def __str__(self):
        return f'{self.get_scope_display()} — {self.user} — {self.store.slug}'
