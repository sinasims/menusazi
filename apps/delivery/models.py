"""Delivery zones, couriers and manual courier assignment (PRD section 13).

Everything is tenant-scoped to ``tenants.Store``. Status changes are driven by
``apps.delivery.services`` so the lifecycle stays consistent everywhere.
"""
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class DeliveryZone(models.Model):
    """A delivery area with its own pricing rules."""

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='delivery_zones',
        verbose_name='فروشگاه',
    )
    name = models.CharField('نام منطقه', max_length=80)
    fee = models.DecimalField(
        'هزینه ارسال (تومان)', max_digits=12, decimal_places=0, default=0,
        validators=[MinValueValidator(0)],
    )
    min_order = models.DecimalField(
        'حداقل مبلغ سفارش (تومان)', max_digits=12, decimal_places=0, default=0,
        validators=[MinValueValidator(0)],
    )
    free_over = models.DecimalField(
        'ارسال رایگان از (تومان)', max_digits=12, decimal_places=0,
        null=True, blank=True, validators=[MinValueValidator(0)],
        help_text='خالی = ارسال رایگانی وجود ندارد.',
    )
    estimated_minutes = models.PositiveIntegerField('زمان تقریبی ارسال (دقیقه)', default=30)
    is_active = models.BooleanField('فعال', default=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'منطقه ارسال'
        verbose_name_plural = 'مناطق ارسال'
        ordering = ['name']
        unique_together = [('store', 'name')]

    def __str__(self):
        return f'{self.name} ({self.store.slug})'

    def clean(self):
        errors = {}
        if self.free_over is not None and self.free_over < 0:
            errors['free_over'] = 'مبلغ ارسال رایگان نمیتواند منفی باشد.'
        if (self.free_over is not None and self.min_order is not None
                and self.free_over < self.min_order):
            errors['free_over'] = 'آستانه ارسال رایگان باید بیشتر از حداقل مبلغ سفارش باشد.'
        if self.estimated_minutes < 1:
            errors['estimated_minutes'] = 'زمان تقریبی ارسال باید حداقل ۱ دقیقه باشد.'
        if errors:
            raise ValidationError(errors)


class Courier(models.Model):
    """A store's courier; optionally linked to a dashboard user account."""

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='couriers',
        verbose_name='فروشگاه',
    )
    name = models.CharField('نام پیک', max_length=120)
    phone = models.CharField('موبایل', max_length=20)
    user = models.ForeignKey(
        'accounts.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='courier_profiles', verbose_name='حساب کاربری',
    )
    is_active = models.BooleanField('فعال', default=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'پیک'
        verbose_name_plural = 'پیکها'
        ordering = ['name']
        indexes = [models.Index(fields=['store', 'is_active'])]

    def __str__(self):
        return f'{self.name} — {self.phone}'

    def clean(self):
        errors = {}
        if not (self.name or '').strip():
            errors['name'] = 'نام پیک الزامی است.'
        if not (self.phone or '').strip():
            errors['phone'] = 'شماره موبایل پیک الزامی است.'
        if errors:
            raise ValidationError(errors)


class Delivery(models.Model):
    """One delivery assignment per delivery order."""

    class Status(models.TextChoices):
        PENDING_ASSIGNMENT = 'pending_assignment', 'در انتظار تعیین پیک'
        ASSIGNED = 'assigned', 'پیک تعیین شد'
        PICKED_UP = 'picked_up', 'دریافت شده توسط پیک'
        IN_TRANSIT = 'in_transit', 'در مسیر ارسال'
        DELIVERED = 'delivered', 'تحویل داده شد'
        FAILED = 'failed', 'ارسال ناموفق'
        CANCELLED = 'cancelled', 'لغو شده'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='deliveries',
        verbose_name='فروشگاه',
    )
    order = models.OneToOneField(
        'orders.Order', on_delete=models.CASCADE, related_name='delivery_assignment',
        verbose_name='سفارش',
    )
    courier = models.ForeignKey(
        Courier, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='deliveries', verbose_name='پیک',
    )
    zone = models.ForeignKey(
        DeliveryZone, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='deliveries', verbose_name='منطقه ارسال',
    )
    status = models.CharField(
        'وضعیت ارسال', max_length=20, choices=Status.choices,
        default=Status.PENDING_ASSIGNMENT,
    )
    assigned_at = models.DateTimeField('زمان تعیین پیک', null=True, blank=True)
    picked_up_at = models.DateTimeField('زمان دریافت توسط پیک', null=True, blank=True)
    delivered_at = models.DateTimeField('زمان تحویل', null=True, blank=True)
    note = models.TextField('توضیحات ارسال', blank=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'ارسال'
        verbose_name_plural = 'ارسالها'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['store', 'status']),
            models.Index(fields=['courier', 'status']),
        ]

    def __str__(self):
        return f'ارسال {self.order.display_number} — {self.get_status_display()}'

    def clean(self):
        errors = {}
        if self.order_id and self.store_id and self.order.store_id != self.store_id:
            errors['order'] = 'سفارش انتخابشده به این فروشگاه تعلق ندارد.'
        if self.courier_id and self.store_id and self.courier.store_id != self.store_id:
            errors['courier'] = 'پیک انتخابشده به این فروشگاه تعلق ندارد.'
        if self.zone_id and self.store_id and self.zone.store_id != self.store_id:
            errors['zone'] = 'منطقه انتخابشده به این فروشگاه تعلق ندارد.'
        if self.picked_up_at and self.assigned_at and self.picked_up_at < self.assigned_at:
            errors['picked_up_at'] = 'زمان دریافت پیک نمیتواند قبل از تعیین پیک باشد.'
        if self.delivered_at and self.picked_up_at and self.delivered_at < self.picked_up_at:
            errors['delivered_at'] = 'زمان تحویل نمیتواند قبل از دریافت پیک باشد.'
        if errors:
            raise ValidationError(errors)

    @property
    def is_active(self):
        """Delivery still in progress (can be tracked by the assigned courier)."""
        return self.status in {
            self.Status.ASSIGNED, self.Status.PICKED_UP, self.Status.IN_TRANSIT,
        }
