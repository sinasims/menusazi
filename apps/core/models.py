"""Site-wide editable settings and landing-page content.

These values are public (brand, socials, SEO defaults, landing copy) and are
edited by super-users in the admin. Environment variables still act as
fallbacks: an empty field means "use the value from settings/.env".
"""
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.files import AutoDeleteFilesMixin
from apps.core.text import clean_plain_text
from apps.core.validators import validate_store_image


class SiteSettings(AutoDeleteFilesMixin, models.Model):
    """Singleton row (pk=1) with platform-level, non-secret settings."""

    # ---------------------------------------------------------------- #
    # Branding
    # ---------------------------------------------------------------- #
    brand_name = models.CharField(
        'نام برند', max_length=100, blank=True,
        help_text='اگر خالی بماند، BRAND_NAME از فایل .env استفاده می‌شود.',
    )
    brand_name_latin = models.CharField(
        'نام لاتین برند', max_length=100, blank=True,
        help_text='اگر خالی بماند، BRAND_NAME_LATIN از .env استفاده می‌شود.',
    )
    brand_tagline = models.CharField(
        'شعار / تگ‌لاین', max_length=200, blank=True,
        help_text='اگر خالی بماند، BRAND_TAGLINE از .env استفاده می‌شود.',
    )
    logo = models.ImageField(
        'لوگوی برند', upload_to='site/branding/', blank=True,
        validators=[validate_store_image],
        help_text='برای JSON-LD و OG استفاده می‌شود. خالی = لوگوی پیش‌فرض پروژه.',
    )
    og_default_image = models.ImageField(
        'تصویر پیش‌فرض OG', upload_to='site/branding/', blank=True,
        validators=[validate_store_image],
        help_text='تصویر ۱۲۰۰×۶۳۰ پیشنهاد می‌شود. خالی = تصویر پیش‌فرض پروژه.',
    )
    default_meta_description = models.TextField(
        'توضیح متای پیش‌فرض', blank=True,
        help_text='اگر خالی بماند، از تگ‌لاین برند استفاده می‌شود.',
    )

    # ---------------------------------------------------------------- #
    # Contact
    # ---------------------------------------------------------------- #
    support_phone = models.CharField('تلفن پشتیبانی', max_length=30, blank=True)
    support_email = models.EmailField('ایمیل پشتیبانی', blank=True)

    # ---------------------------------------------------------------- #
    # Social profiles (schema.org sameAs)
    # ---------------------------------------------------------------- #
    social_instagram = models.URLField('اینستاگرام', blank=True)
    social_twitter = models.URLField('ایکس / توییتر', blank=True)
    social_linkedin = models.URLField('لینکدین', blank=True)
    social_telegram = models.URLField('تلگرام', blank=True)
    social_youtube = models.URLField('یوتیوب', blank=True)

    # ---------------------------------------------------------------- #
    # Landing hero and section headings
    # ---------------------------------------------------------------- #
    hero_badge = models.CharField('برچسب بالای هیرو', max_length=120, blank=True)
    hero_title_prefix = models.CharField('عنوان هیرو — بخش اول', max_length=120, blank=True)
    hero_title_highlight = models.CharField('عنوان هیرو — کلمه تاکیدی', max_length=60, blank=True)
    hero_title_suffix = models.CharField('عنوان هیرو — بخش آخر', max_length=120, blank=True)
    hero_subtitle = models.TextField('زیرعنوان هیرو', blank=True)
    features_title = models.CharField('عنوان بخش ویژگی‌ها', max_length=120, blank=True)
    features_subtitle = models.TextField('زیرعنوان بخش ویژگی‌ها', blank=True)
    faq_title = models.CharField('عنوان بخش سوالات متداول', max_length=120, blank=True)

    updated_at = models.DateTimeField('آخرین ویرایش', auto_now=True)

    _PLAIN_FIELDS = (
        'brand_name', 'brand_name_latin', 'brand_tagline',
        'default_meta_description', 'support_phone', 'support_email',
        'hero_badge', 'hero_title_prefix', 'hero_title_highlight',
        'hero_title_suffix', 'hero_subtitle', 'features_title',
        'features_subtitle', 'faq_title',
    )

    class Meta:
        verbose_name = 'تنظیمات سایت'
        verbose_name_plural = 'تنظیمات سایت'

    def __str__(self):
        return 'تنظیمات سایت'

    def clean(self):
        super().clean()
        for name in self._PLAIN_FIELDS:
            setattr(self, name, clean_plain_text(getattr(self, name, '')))

    def save(self, *args, **kwargs):
        # Enforce the singleton: every save targets the same row.
        self.pk = 1
        for name in self._PLAIN_FIELDS:
            setattr(self, name, clean_plain_text(getattr(self, name, '')))
        super().save(*args, **kwargs)


class LandingFeature(models.Model):
    """Editable feature card on the landing page."""

    icon = models.CharField('آیکون (ایموجی)', max_length=8, blank=True)
    title = models.CharField('عنوان', max_length=120)
    text = models.TextField('متن')
    sort_order = models.PositiveIntegerField('ترتیب', default=0)
    is_active = models.BooleanField('فعال', default=True)

    class Meta:
        verbose_name = 'ویژگی صفحه اصلی'
        verbose_name_plural = 'ویژگی‌های صفحه اصلی'
        ordering = ('sort_order', 'id')

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if not clean_plain_text(self.title):
            raise ValidationError({'title': 'عنوان نمی‌تواند خالی باشد.'})

    def save(self, *args, **kwargs):
        self.icon = clean_plain_text(self.icon)
        self.title = clean_plain_text(self.title)
        self.text = clean_plain_text(self.text)
        super().save(*args, **kwargs)


class LandingFAQ(models.Model):
    """Editable FAQ entry on the landing page."""

    question = models.CharField('سوال', max_length=255)
    answer = models.TextField('پاسخ')
    sort_order = models.PositiveIntegerField('ترتیب', default=0)
    is_active = models.BooleanField('فعال', default=True)

    class Meta:
        verbose_name = 'سوال متداول'
        verbose_name_plural = 'سوالات متداول صفحه اصلی'
        ordering = ('sort_order', 'id')

    def __str__(self):
        return self.question

    def clean(self):
        super().clean()
        if not clean_plain_text(self.question):
            raise ValidationError({'question': 'سوال نمی‌تواند خالی باشد.'})

    def save(self, *args, **kwargs):
        self.question = clean_plain_text(self.question)
        self.answer = clean_plain_text(self.answer)
        super().save(*args, **kwargs)
