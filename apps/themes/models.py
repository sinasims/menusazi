"""Theme presets and per-store appearance (PRD section 8).

Store themes only expose SAFE design tokens (colors, font, images, section
order). Arbitrary HTML/CSS/JS injection is intentionally not supported.
"""
from django.db import models

from apps.core.files import AutoDeleteFilesMixin
from apps.core.validators import validate_store_image, validate_favicon


def default_section_order():
    return ['about', 'hours', 'contact']


class Theme(models.Model):
    """A design preset shipped by the platform."""

    slug = models.SlugField('نامک', max_length=40, unique=True)
    name = models.CharField('نام', max_length=80)
    description = models.TextField('توضیحات', blank=True)
    defaults = models.JSONField(
        'پیش‌فرض‌ها', default=dict, blank=True,
        help_text='{"primary_color": "#..", "accent_color": "#..", "dark_mode": "auto"}',
    )
    is_active = models.BooleanField('فعال', default=True)
    sort = models.PositiveSmallIntegerField('ترتیب', default=0)

    class Meta:
        verbose_name = 'قالب'
        verbose_name_plural = 'قالب‌ها'
        ordering = ['sort', 'name']

    def __str__(self):
        return self.name


class StoreTheme(AutoDeleteFilesMixin, models.Model):
    class Font(models.TextChoices):
        VAZIRMATN = 'vazirmatn', 'وزیرمتن (پیش‌فرض)'
        SYSTEM = 'system', 'فونت سیستم'

    class DarkMode(models.TextChoices):
        AUTO = 'auto', 'خودکار (طبق دستگاه)'
        LIGHT = 'light', 'همیشه روشن'
        DARK = 'dark', 'همیشه تیره'

    store = models.OneToOneField(
        'tenants.Store', on_delete=models.CASCADE, related_name='theme_config',
        verbose_name='فروشگاه',
    )
    theme = models.ForeignKey(
        Theme, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='store_themes', verbose_name='قالب اعمال‌شده',
    )
    primary_color = models.CharField('رنگ اصلی', max_length=7, default='#874e37')
    accent_color = models.CharField('رنگ تاکیدی', max_length=7, default='#f59e0b')
    font = models.CharField('فونت', max_length=20, choices=Font.choices, default=Font.VAZIRMATN)
    dark_mode = models.CharField(
        'حالت تیره', max_length=10, choices=DarkMode.choices, default=DarkMode.AUTO
    )
    logo = models.ImageField(
        'لوگو', upload_to='themes/logos/', blank=True, null=True,
        validators=[validate_store_image],
    )
    cover = models.ImageField(
        'تصویر کاور', upload_to='themes/covers/', blank=True, null=True,
        validators=[validate_store_image],
    )
    favicon_ico = models.FileField(
        'فاوآیکون (ICO)', upload_to='themes/favicons/', blank=True, null=True,
        validators=[validate_favicon],
        help_text='فایل .ico کلاسیک برای مرورگرهای قدیمی. چند رزولوشن در یک فایل پشتیبانی می‌شود.',
    )
    favicon_png = models.ImageField(
        'فاوآیکون (PNG)', upload_to='themes/favicons/', blank=True, null=True,
        validators=[validate_favicon],
        help_text='فایل .png (ترجیحاً ۱۹۲×۱۹۲ یا ۹۶×۹۶) برای مرورگرهای مدرن.',
    )
    favicon_svg = models.FileField(
        'فاوآیکون (SVG)', upload_to='themes/favicons/', blank=True, null=True,
        validators=[validate_favicon],
        help_text='فایل .svg مقیاس‌پذیر برای نمایش در هر رزولوشنی.',
    )
    show_hero = models.BooleanField('نمایش بنر بالای منو', default=True)
    show_about = models.BooleanField('نمایش بخش «درباره ما»', default=True)
    show_hours = models.BooleanField('نمایش ساعات کاری', default=True)
    show_contact = models.BooleanField('نمایش اطلاعات تماس', default=True)
    show_search = models.BooleanField('نمایش جستجو', default=True)
    show_best_sellers = models.BooleanField('نمایش «پرفروش‌ترین‌ها» در منو', default=True)
    show_branding = models.BooleanField(
        'نمایش نشان «ساخته‌شده با» در منو', default=True,
        help_text='حذف نشان فقط در پلن‌های مجاز ممکن است.',
    )
    section_order = models.JSONField(
        'ترتیب بخش‌های انتهای منو', default=default_section_order, blank=True,
    )
    published = models.BooleanField('منو منتشر شده', default=True)
    updated_at = models.DateTimeField('به‌روزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'قالب فروشگاه'
        verbose_name_plural = 'قالب‌های فروشگاه'

    def __str__(self):
        return f'ظاهر {self.store}'

    # ------------------------------------------------------------------ #
    # Favicon helpers
    # ------------------------------------------------------------------ #
    def get_favicon_urls(self, request=None):
        """
        Return a dict with favicon URLs for the store theme, with fallback chain:

        1. Store's custom favicon (ICO/PNG/SVG) if uploaded.
        2. Menu default favicon from static files (menu-default.*).
        3. Platform favicon from static files (favicon.*).

        The dict keys are: ico, png, svg, apple_touch.
        """
        from django.templatetags.static import static

        def build_url(field_file, fallback_name):
            if field_file and getattr(field_file, 'name', ''):
                return field_file.url
            return static(f'favicon/{fallback_name}')

        return {
            'ico': build_url(self.favicon_ico, 'menu-default.ico'),
            'png': build_url(self.favicon_png, 'menu-default.png'),
            'svg': build_url(self.favicon_svg, 'menu-default.svg'),
            'apple_touch': static('favicon/apple-touch-icon.png'),
        }

    def has_custom_favicon(self):
        """Check if store has at least one custom favicon uploaded."""
        return any([
            self.favicon_ico and self.favicon_ico.name,
            self.favicon_png and self.favicon_png.name,
            self.favicon_svg and self.favicon_svg.name,
        ])
