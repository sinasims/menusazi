"""Coupons and their usage history (PRD 15).

All monetary values are in **Toman**. A coupon is always scoped to one store;
codes are only unique inside that store.
"""
from django.core.exceptions import ValidationError
from django.db import models


class Coupon(models.Model):
    class Kind(models.TextChoices):
        PERCENT = 'percent', 'درصدی'
        AMOUNT = 'amount', 'مبلغ ثابت'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='coupons',
        verbose_name='فروشگاه',
    )
    code = models.CharField('کد کوپن', max_length=40, help_text='کدی که مشتری وارد میکند.')
    kind = models.CharField('نوع تخفیف', max_length=10, choices=Kind.choices, default=Kind.PERCENT)
    value = models.DecimalField(
        'مقدار تخفیف', max_digits=12, decimal_places=0,
        help_text='درصد (۱ تا ۱۰۰) یا مبلغ ثابت به تومان.',
    )
    min_order = models.DecimalField(
        'حداقل مبلغ سفارش (تومان)', max_digits=14, decimal_places=0, default=0,
    )
    max_discount = models.DecimalField(
        'سقف تخفیف (تومان)', max_digits=14, decimal_places=0,
        null=True, blank=True, help_text='خالی = نامحدود.',
    )
    starts_at = models.DateTimeField('زمان شروع', null=True, blank=True)
    ends_at = models.DateTimeField('زمان پایان', null=True, blank=True)
    usage_limit = models.PositiveIntegerField(
        'حداکثر تعداد مصرف', null=True, blank=True, help_text='خالی = نامحدود.',
    )
    used_count = models.PositiveIntegerField('تعداد مصرفشده', default=0)
    per_customer_limit = models.PositiveIntegerField(
        'سقف مصرف هر مشتری', default=0, help_text='۰ = نامحدود.',
    )
    product = models.ForeignKey(
        'catalog.Product', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='coupons', verbose_name='محصول واجد شرط',
        help_text='خالی = تمام محصولات.',
    )
    category = models.ForeignKey(
        'catalog.Category', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='coupons', verbose_name='دسته واجد شرط',
        help_text='خالی = تمام دستهها.',
    )
    is_active = models.BooleanField('فعال', default=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'کوپن'
        verbose_name_plural = 'کوپنها'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'code'], name='uniq_coupon_code_per_store',
            ),
        ]
        indexes = [models.Index(fields=['store', 'is_active'])]

    def __str__(self):
        return f'{self.code} — {self.store.slug if self.store_id else "?"}'

    def clean(self):
        super().clean()
        errors = {}
        if self.value is not None and self.value <= 0:
            errors['value'] = 'مقدار تخفیف باید بزرگتر از صفر باشد.'
        if self.kind == self.Kind.PERCENT and self.value is not None and self.value > 100:
            errors['value'] = 'تخفیف درصدی نمیتواند بیشتر از ۱۰۰ باشد.'
        if self.min_order is not None and self.min_order < 0:
            errors['min_order'] = 'حداقل مبلغ سفارش نمیتواند منفی باشد.'
        if self.max_discount is not None and self.max_discount <= 0:
            errors['max_discount'] = 'سقف تخفیف باید بزرگتر از صفر باشد.'
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            errors['ends_at'] = 'زمان پایان باید بعد از زمان شروع باشد.'
        if self.store_id:
            if self.product_id and self.product.store_id != self.store_id:
                errors['product'] = 'محصول انتخابشده متعلق به این فروشگاه نیست.'
            if self.category_id and self.category.store_id != self.store_id:
                errors['category'] = 'دسته انتخابشده متعلق به این فروشگاه نیست.'
        if errors:
            raise ValidationError(errors)


class CouponUse(models.Model):
    """One consumption of a coupon; ``order`` is attached after order creation."""

    coupon = models.ForeignKey(
        Coupon, on_delete=models.CASCADE, related_name='uses', verbose_name='کوپن',
    )
    order = models.ForeignKey(
        'orders.Order', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='coupon_uses', verbose_name='سفارش',
    )
    phone = models.CharField('موبایل مشتری', max_length=20, db_index=True)
    amount = models.DecimalField('مبلغ تخفیف (تومان)', max_digits=14, decimal_places=0)
    created_at = models.DateTimeField('زمان مصرف', auto_now_add=True)

    class Meta:
        verbose_name = 'مصرف کوپن'
        verbose_name_plural = 'مصرفهای کوپن'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['coupon', 'phone'])]

    def __str__(self):
        return f'{self.coupon.code} — {self.phone} — {self.amount} تومان'
