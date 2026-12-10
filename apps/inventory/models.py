"""Inventory: ingredients, recipe items and stock movements (PRD §14)."""
from django.conf import settings
from django.db import models


class Ingredient(models.Model):
    """A tenant-owned raw material with a current and a threshold stock."""

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='ingredients',
        verbose_name='فروشگاه',
    )
    name = models.CharField('نام ماده اولیه', max_length=120)
    unit = models.CharField(
        'واحد', max_length=30, default='گرم',
        help_text='مثلاً گرم، کیلوگرم، میلی لیتر، لیتر یا عدد',
    )
    barcode = models.CharField(
        'کد بارکد', max_length=64, blank=True,
        help_text='کد یکتای ماده اولیه برای اسکنر بارکد یا اسکن دوربین.',
    )
    current_stock = models.DecimalField(
        'موجودی فعلی', max_digits=14, decimal_places=2, default=0,
    )
    min_stock = models.DecimalField(
        'حد هشدار', max_digits=14, decimal_places=2, default=0,
        help_text='وقتی موجودی برابر یا کمتر از این مقدار شود، هشدار نمایش داده میشود.',
    )
    is_active = models.BooleanField('فعال', default=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'ماده اولیه'
        verbose_name_plural = 'مواد اولیه'
        ordering = ['name']
        indexes = [models.Index(fields=['store', 'is_active'])]
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'name'], name='uniq_ingredient_name_per_store',
            ),
        ]

    def __str__(self):
        return f'{self.name} ({self.unit}) — {self.store.slug}'


class RecipeItem(models.Model):
    """How much of one ingredient a single product consumes."""

    product = models.ForeignKey(
        'catalog.Product', on_delete=models.CASCADE, related_name='recipe_items',
        verbose_name='محصول',
    )
    ingredient = models.ForeignKey(
        Ingredient, on_delete=models.CASCADE, related_name='recipe_items',
        verbose_name='ماده اولیه',
    )
    quantity = models.DecimalField(
        'مقدار مصرف به ازای هر محصول', max_digits=12, decimal_places=2,
    )

    class Meta:
        verbose_name = 'آیتم دستور پخت'
        verbose_name_plural = 'دستور پختها'
        ordering = ['ingredient__name']
        constraints = [
            models.UniqueConstraint(
                fields=['product', 'ingredient'], name='uniq_recipe_item_per_product',
            ),
        ]

    def __str__(self):
        return f'{self.product.name} ← {self.ingredient.name}: {self.quantity} {self.ingredient.unit}'


class StockMovement(models.Model):
    """An immutable audit record of a stock change.

    ``quantity`` is always stored as the effective signed delta: a positive
    value increases stock, a negative value decreases it. See
    :mod:`apps.inventory.services` for the sign rules of each ``kind``.
    """

    class Kind(models.TextChoices):
        INBOUND = 'inbound', 'ورودی'
        USAGE = 'usage', 'مصرف سفارش'
        WASTE = 'waste', 'ضایعات'
        ADJUSTMENT = 'adjustment', 'تنظیم دستی'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='stock_movements',
        verbose_name='فروشگاه',
    )
    ingredient = models.ForeignKey(
        Ingredient, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='movements', verbose_name='ماده اولیه',
    )
    kind = models.CharField('نوع حرکت', max_length=12, choices=Kind.choices)
    quantity = models.DecimalField(
        'مقدار (علامت دار)', max_digits=14, decimal_places=2,
    )
    note = models.TextField('توضیحات', blank=True)
    reference = models.CharField(
        'کد مرجع', max_length=100, blank=True, default='', db_index=True,
        help_text='مثلاً order:12 برای مصرف/بازگشت یک سفارش.',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='inventory_movements', verbose_name='ثبت کننده',
    )
    created_at = models.DateTimeField('زمان ثبت', auto_now_add=True)

    class Meta:
        verbose_name = 'حرکت موجودی'
        verbose_name_plural = 'حرکتهای موجودی'
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['store', '-created_at'])]

    def __str__(self):
        label = self.ingredient.name if self.ingredient_id else '—'
        sign = '+' if self.quantity > 0 else ''
        return f'{self.get_kind_display()} {label}: {sign}{self.quantity}'
