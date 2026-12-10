"""Menu catalog: categories, products, variants and modifier groups.

Prices are stored in **Toman**. The final price of an order is always
calculated on the server — client-sent prices are never trusted (PRD 9.3).
"""
from django.db import models
from django.core.validators import MaxValueValidator, MinValueValidator

from apps.core.files import AutoDeleteFilesMixin
from apps.core.validators import validate_glb_model, validate_store_image

from .utils import normalize_terms


class Category(AutoDeleteFilesMixin, models.Model):
    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='categories',
        verbose_name='فروشگاه',
    )
    name = models.CharField('نام', max_length=100)
    description = models.TextField('توضیحات', blank=True)
    image = models.ImageField(
        'تصویر', upload_to='catalog/categories/', blank=True, null=True,
        validators=[validate_store_image],
    )
    sort = models.PositiveSmallIntegerField('ترتیب نمایش', default=0)
    is_active = models.BooleanField('فعال', default=True)
    visible_from = models.DateTimeField('نمایش از', null=True, blank=True)
    visible_until = models.DateTimeField('نمایش تا', null=True, blank=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('به‌روزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'دسته‌بندی'
        verbose_name_plural = 'دسته‌بندی‌ها'
        ordering = ['sort', 'name']
        indexes = [models.Index(fields=['store', 'is_active'])]

    def __str__(self):
        return f'{self.name} — {self.store.slug}'


class Product(AutoDeleteFilesMixin, models.Model):
    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='products',
        verbose_name='فروشگاه',
    )
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='products', verbose_name='دسته‌بندی',
    )
    name = models.CharField('نام', max_length=150)
    description = models.TextField('توضیحات', blank=True)
    price = models.DecimalField('قیمت (تومان)', max_digits=12, decimal_places=0)
    sale_price = models.DecimalField(
        'قیمت تخفیف‌خورده (تومان)', max_digits=12, decimal_places=0,
        null=True, blank=True,
    )
    prep_time_minutes = models.PositiveSmallIntegerField(
        'زمان آماده‌سازی (دقیقه)', null=True, blank=True,
    )
    stock = models.PositiveIntegerField(
        'موجودی', null=True, blank=True,
        help_text='خالی = نامحدود؛ صفر = ناموجود',
    )
    tags = models.JSONField('برچسب‌ها', default=list, blank=True)
    allergens = models.JSONField('آلرژن‌ها', default=list, blank=True)
    image = models.ImageField(
        'تصویر اصلی', upload_to='catalog/products/', blank=True, null=True,
        validators=[validate_store_image],
        help_text='حتماً عکس بدون پسزمینه آپلود کنید (PNG/WebP با قسمت شفاف) تا در منوی تاریک جذاب دیده شود.',
    )
    model_3d = models.FileField(
        'مدل سهبعدی (GLB)', upload_to='catalog/models/', blank=True, null=True,
        validators=[validate_glb_model],
        help_text='اختیاری: یک فایل تکفایلی .glb (حداکثر 20MB) که داخل مدال محصول قابل چرخش است.',
    )
    is_published = models.BooleanField('منتشر شده', default=True)
    sort = models.PositiveSmallIntegerField('ترتیب نمایش', default=0)
    modifier_groups = models.ManyToManyField(
        'ModifierGroup', related_name='products', blank=True, verbose_name='گروه‌های افزودنی',
    )
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('به‌روزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'محصول'
        verbose_name_plural = 'محصولات'
        ordering = ['sort', 'name']
        indexes = [models.Index(fields=['store', 'is_published'])]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        # Defensive: never persist legacy stringified lists or nested quotes.
        self.tags = normalize_terms(self.tags)
        self.allergens = normalize_terms(self.allergens)
        return super().save(*args, **kwargs)

    @property
    def effective_price(self):
        if self.sale_price is not None and self.sale_price > 0:
            return self.sale_price
        return self.price

    @property
    def is_on_sale(self):
        return self.sale_price is not None and 0 < self.sale_price < self.price

    @property
    def is_available(self):
        return self.is_published and (self.stock is None or self.stock > 0)


class ProductImage(AutoDeleteFilesMixin, models.Model):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name='gallery', verbose_name='محصول'
    )
    image = models.ImageField(
        'تصویر', upload_to='catalog/gallery/',
        validators=[validate_store_image],
        help_text='تصویر بدون پسزمینه (PNG/WebP شفاف) آپلود کنید تا روی نورپردازی منو بهدرستی بنشیند.',
    )
    sort = models.PositiveSmallIntegerField('ترتیب', default=0)

    class Meta:
        verbose_name = 'تصویر محصول'
        verbose_name_plural = 'تصاویر محصول'
        ordering = ['sort']

    def __str__(self):
        return f'تصویر {self.product}'


class ProductVariant(models.Model):
    """A selectable variant of a product (size, type, …) with a price delta."""

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='variants',
        verbose_name='فروشگاه',
    )
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name='variants', verbose_name='محصول'
    )
    name = models.CharField('نام تنوع', max_length=100)
    price_delta = models.DecimalField(
        'تغییر قیمت (تومان)', max_digits=12, decimal_places=0, default=0,
        help_text='می‌تواند منفی باشد.',
    )
    is_active = models.BooleanField('فعال', default=True)
    sort = models.PositiveSmallIntegerField('ترتیب', default=0)

    class Meta:
        verbose_name = 'تنوع محصول'
        verbose_name_plural = 'تنوع‌های محصول'
        ordering = ['sort', 'name']

    def __str__(self):
        return f'{self.product} — {self.name}'


class ModifierGroup(models.Model):
    """Option group (size, cheese, extra…) with min/max selection rules."""

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='modifier_groups',
        verbose_name='فروشگاه',
    )
    name = models.CharField('نام گروه', max_length=100)
    min_select = models.PositiveSmallIntegerField('حداقل انتخاب', default=0)
    max_select = models.PositiveSmallIntegerField('حداکثر انتخاب', default=1)
    required = models.BooleanField('اجباری', default=False)
    sort = models.PositiveSmallIntegerField('ترتیب', default=0)
    is_active = models.BooleanField('فعال', default=True)

    class Meta:
        verbose_name = 'گروه افزودنی'
        verbose_name_plural = 'گروه‌های افزودنی'
        ordering = ['sort', 'name']

    def __str__(self):
        return self.name


class ModifierOption(models.Model):
    group = models.ForeignKey(
        ModifierGroup, on_delete=models.CASCADE, related_name='options', verbose_name='گروه'
    )
    name = models.CharField('نام گزینه', max_length=100)
    price_delta = models.DecimalField(
        'قیمت اضافه (تومان)', max_digits=12, decimal_places=0, default=0
    )
    is_active = models.BooleanField('فعال', default=True)
    sort = models.PositiveSmallIntegerField('ترتیب', default=0)

    class Meta:
        verbose_name = 'گزینه افزودنی'
        verbose_name_plural = 'گزینه‌های افزودنی'
        ordering = ['sort', 'name']

    def __str__(self):
        return f'{self.group}: {self.name}'


class ProductReview(models.Model):
    """A customer's rating + comment for one product inside one order.

    The (store, order, product) triple is unique, so re-submitting the same
    form *edits* the earlier review instead of stacking duplicates — the
    customer can change their mind, but cannot inflate a product's score.
    Reviews start visible; the panel can hide one that needs moderation.
    """
    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='product_reviews',
        verbose_name='فروشگاه',
    )
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name='reviews', verbose_name='محصول',
    )
    order = models.ForeignKey(
        'orders.Order', on_delete=models.CASCADE, related_name='product_reviews',
        verbose_name='سفارش',
    )
    rating = models.PositiveSmallIntegerField(
        'امتیاز', validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    comment = models.TextField('نظر', max_length=1000, blank=True)
    is_visible = models.BooleanField('نمایش داده شود', default=True)
    created_at = models.DateTimeField('تاریخ ثبت', auto_now_add=True)
    updated_at = models.DateTimeField('به‌روزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'نظر مشتری'
        verbose_name_plural = 'نظرات مشتریان'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'order', 'product'],
                name='unique_review_per_order_item',
            ),
        ]
        indexes = [
            models.Index(fields=['store', 'product', 'is_visible']),
        ]

    def __str__(self):
        return f'{self.product} — {self.rating}/5'
