import uuid

from django.conf import settings
from django.db import models

from apps.core.files import AutoDeleteFilesMixin, RichTextCleanupMixin
from apps.core.validators import validate_store_image


def default_working_hours():
    """Open every day, 09:00–23:00 (Persian week starts on Saturday)."""
    return {
        day: {'open': '09:00', 'close': '23:00', 'closed': False}
        for day in ('شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه')
    }


class Store(AutoDeleteFilesMixin, RichTextCleanupMixin, models.Model):
    """A tenant: one cafe / restaurant / fastfood shop on the platform."""

    class Status(models.TextChoices):
        SETUP_PENDING = 'setup_pending', 'در حال راه‌اندازی'
        ACTIVE = 'active', 'فعال'
        SUSPENDED = 'suspended', 'معلق'
        ARCHIVED = 'archived', 'بایگانی'

    class BusinessType(models.TextChoices):
        CAFE = 'cafe', 'کافه'
        RESTAURANT = 'restaurant', 'رستوران'
        FASTFOOD = 'fastfood', 'فست‌فود'
        JUICE = 'juice', 'آبمیوه‌فروشی'
        BAKERY = 'bakery', 'نانوایی و شیرینی‌پزی'
        TEAHOUSE = 'teahouse', 'چایخانه'
        OTHER = 'other', 'سایر'

    uuid = models.UUIDField('شناسه عمومی', default=uuid.uuid4, editable=False, unique=True)
    slug = models.SlugField(
        'نامک',
        max_length=50,
        unique=True,
        allow_unicode=False,
        help_text='آدرس منو: زیردامنه‌ای مانند rosta در rosta.your-domain.ir',
    )
    name = models.CharField('نام فروشگاه', max_length=120)
    business_type = models.CharField(
        'نوع کسب‌وکار', max_length=20, choices=BusinessType.choices, default=BusinessType.CAFE
    )
    phone = models.CharField('تلفن', max_length=20)
    email = models.EmailField('ایمیل', blank=True)
    city = models.CharField('شهر', max_length=64, blank=True)
    address = models.TextField('آدرس', blank=True)
    latitude = models.DecimalField('عرض جغرافیایی', max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField('طول جغرافیایی', max_digits=9, decimal_places=6, null=True, blank=True)
    description = models.TextField('درباره فروشگاه', blank=True)
    # Rich «about us» text for the public about page (sanitised on render).
    about_rich = models.TextField('متن دربارهٔ ما', blank=True)
    logo = models.ImageField(
        'لوگو', upload_to='stores/logos/', blank=True, null=True,
        validators=[validate_store_image],
    )
    cover = models.ImageField(
        'تصویر کاور', upload_to='stores/covers/', blank=True, null=True,
        validators=[validate_store_image],
    )
    status = models.CharField(
        'وضعیت', max_length=20, choices=Status.choices, default=Status.ACTIVE
    )
    is_featured = models.BooleanField('نمایش در لندینگ', default=False)
    timezone = models.CharField('منطقه زمانی', max_length=50, default='Asia/Tehran')
    working_hours = models.JSONField('ساعات کاری', default=default_working_hours, blank=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('تاریخ به‌روزرسانی', auto_now=True)

    # External order notifications (managed from the store panel)
    sms_notifications_enabled = models.BooleanField('ارسال اعلان پیامکی', default=False)
    notification_phone = models.CharField(
        'شماره موبایل برای اعلان sms', max_length=20, blank=True,
        help_text='پیامک سفارشهای جدید به این شماره ارسال میشود (مثال: 09121234567).',
    )
    telegram_notifications_enabled = models.BooleanField('ارسال اعلان تلگرام', default=False)
    telegram_chat_id = models.CharField(
        'شناسه چت تلگرام', max_length=60, blank=True,
        help_text='شناسه چت خود را از ربات @userinfobot بدست آورید (مثال: 123456789).',
    )

    # Rich-text fields that may contain /media/... URLs (Quill editor uploads)
    _rich_text_fields = ['about_rich', 'description']

    class Meta:
        verbose_name = 'فروشگاه'
        verbose_name_plural = 'فروشگاه‌ها'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status'])]

    def __str__(self):
        return f'{self.name} ({self.slug})'

    @property
    def is_public(self):
        return self.status == self.Status.ACTIVE

    @property
    def menu_url(self):
        from .services import store_menu_url

        return store_menu_url(self)


class StoreMembership(AutoDeleteFilesMixin, models.Model):
    """A user's role inside one store — account alone never grants access (PRD 4.6)."""

    class Role(models.TextChoices):
        OWNER = 'owner', 'مالک'
        MANAGER = 'manager', 'مدیر'
        STAFF = 'staff', 'کارمند'
        KITCHEN = 'kitchen', 'آشپز'
        CASHIER = 'cashier', 'صندوقدار'
        WAITER = 'waiter', 'گارسون'
        COURIER = 'courier', 'پیک'

    class Status(models.TextChoices):
        INVITED = 'invited', 'در انتظار پذیرش'
        ACTIVE = 'active', 'فعال'
        DISABLED = 'disabled', 'غیرفعال'

    store = models.ForeignKey(
        Store, on_delete=models.CASCADE, related_name='memberships', verbose_name='فروشگاه'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='store_memberships',
        verbose_name='کاربر',
    )
    role = models.CharField('نقش', max_length=10, choices=Role.choices, default=Role.STAFF)
    status = models.CharField(
        'وضعیت', max_length=10, choices=Status.choices, default=Status.ACTIVE
    )
    # Public team card on the menu's «درباره ما» page — edited by the member
    # themselves from the panel's «پروفایل من» page.
    title = models.CharField('سمت', max_length=80, blank=True)
    bio = models.TextField('معرفی کوتاه', blank=True)
    photo = models.ImageField(
        'عکس', upload_to='staff/photos/', blank=True, null=True,
        validators=[validate_store_image],
    )
    show_on_menu = models.BooleanField('نمایش در صفحهٔ دربارهٔ ما', default=True)
    joined_at = models.DateTimeField('تاریخ عضویت', auto_now_add=True)

    class Meta:
        verbose_name = 'عضویت فروشگاه'
        verbose_name_plural = 'عضویت‌های فروشگاه'
        unique_together = [('store', 'user')]
        indexes = [models.Index(fields=['user', 'status'])]

    def __str__(self):
        return f'{self.user} — {self.store} ({self.get_role_display()})'


class Shift(models.Model):
    """A staff shift inside one store — simple weekly schedule entry."""

    store = models.ForeignKey(
        Store, on_delete=models.CASCADE, related_name='shifts', verbose_name='فروشگاه'
    )
    staff = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='shifts',
        verbose_name='کارمند',
    )
    date = models.DateField('تاریخ شیفت')
    start_time = models.TimeField('زمان شروع')
    end_time = models.TimeField('زمان پایان')
    note = models.TextField('توضیح', blank=True)

    class Meta:
        verbose_name = 'برنامه شیفت'
        verbose_name_plural = 'برنامه شیفت‌ها'
        ordering = ['date', 'staff']

    def __str__(self):
        return f'{self.staff} — {self.date} {self.start_time:%H:%M}'


class StoreDomain(models.Model):
    """Custom domain connected to a store (PRD section 7)."""

    store = models.ForeignKey(
        Store, on_delete=models.CASCADE, related_name='domains', verbose_name='فروشگاه'
    )
    domain = models.CharField('دامنه', max_length=253, unique=True)
    verification_token = models.CharField('توکن تأیید', max_length=64, unique=True, editable=False)
    verified_at = models.DateTimeField('زمان تأیید', null=True, blank=True)
    is_primary = models.BooleanField('دامنه اصلی', default=False)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)

    class Meta:
        verbose_name = 'دامنه'
        verbose_name_plural = 'دامنه‌ها'

    def __str__(self):
        return self.domain
