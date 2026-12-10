import uuid

from django.db import models


class Table(models.Model):
    """A table with its own QR code (PRD section 11).

    Scanning a QR only OPENS the menu for that table — it never frees an
    occupied table. Freeing is staff-only and lands in the audit log.
    """

    class Status(models.TextChoices):
        AVAILABLE = 'available', 'آزاد'
        OCCUPIED = 'occupied', 'اشغال'
        RESERVED = 'reserved', 'رزروشده'
        DISABLED = 'disabled', 'خارج از سرویس'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='tables',
        verbose_name='فروشگاه',
    )
    name = models.CharField('نام/شماره میز', max_length=50)
    capacity = models.PositiveSmallIntegerField('ظرفیت', default=4)
    status = models.CharField(
        'وضعیت', max_length=10, choices=Status.choices, default=Status.AVAILABLE
    )
    qr_token = models.UUIDField('توکن QR', default=uuid.uuid4, editable=False, unique=True)
    sort = models.PositiveSmallIntegerField('ترتیب', default=0)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('به‌روزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'میز'
        verbose_name_plural = 'میزها'
        ordering = ['sort', 'name']
        unique_together = [('store', 'name')]

    def __str__(self):
        return f'{self.name} ({self.store.slug})'

    @property
    def qr_url(self):
        from apps.tenants.services import store_menu_url

        return store_menu_url(self.store, table_token=self.qr_token)
