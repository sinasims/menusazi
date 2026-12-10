"""Admin for platform-level, non-secret site configuration.

Only super-users may view or edit these rows: they change the public brand,
SEO metadata and landing copy for every visitor. Secrets (SMS, payment,
Telegram tokens, SECRET_KEY) deliberately stay in ``.env``.
"""
from django.contrib import admin
from django.utils.html import format_html

from .models import LandingFAQ, LandingFeature, SiteSettings


class SuperuserOnlyAdmin(admin.ModelAdmin):
    """Restrict an admin model to active super-users."""

    def has_module_permission(self, request):
        return bool(request.user.is_active and request.user.is_superuser)

    def has_view_permission(self, request, obj=None):
        return bool(request.user.is_active and request.user.is_superuser)

    def has_add_permission(self, request):
        return bool(request.user.is_active and request.user.is_superuser)

    def has_change_permission(self, request, obj=None):
        return bool(request.user.is_active and request.user.is_superuser)

    def has_delete_permission(self, request, obj=None):
        return bool(request.user.is_active and request.user.is_superuser)


@admin.register(SiteSettings)
class SiteSettingsAdmin(SuperuserOnlyAdmin):
    fieldsets = (
        ('برند', {
            'fields': (
                'brand_name', 'brand_name_latin', 'brand_tagline',
                'logo', 'logo_preview', 'og_default_image', 'og_image_preview',
            ),
            'description': (
                'هر فیلد خالی از فایل .env خوانده می‌شود؛ پس می‌توانید فقط '
                'موارد لازم را اینجا تنظیم کنید.'
            ),
        }),
        ('تماس و SEO', {
            'fields': ('support_phone', 'support_email', 'default_meta_description'),
        }),
        ('شبکه‌های اجتماعی (sameAs)', {
            'fields': (
                'social_instagram', 'social_twitter', 'social_linkedin',
                'social_telegram', 'social_youtube',
            ),
            'description': (
                'آدرس کامل پروفایل یا فقط نام کاربری (مثل kafeyar) را وارد کنید. '
                'اگر همه خالی باشند، sameAs از داده‌های ساختاریافته حذف می‌شود.'
            ),
        }),
        ('متن صفحه اصلی', {
            'fields': (
                'hero_badge', 'hero_title_prefix', 'hero_title_highlight',
                'hero_title_suffix', 'hero_subtitle',
                'features_title', 'features_subtitle', 'faq_title',
            ),
            'description': 'فیلدهای خالی با متن پیش‌فرض پروژه پر می‌شوند.',
        }),
        ('اطلاعات', {
            'fields': ('updated_at',),
        }),
    )
    readonly_fields = (
        'updated_at', 'logo_preview', 'og_image_preview',
    )

    @admin.display(description='پیش‌نمایش لوگو')
    def logo_preview(self, obj):
        if obj and obj.logo:
            return format_html(
                '<img src="{}" alt="logo" '
                'style="max-height:64px;max-width:220px;border-radius:8px">',
                obj.logo.url,
            )
        return '— خالی (لوگوی پیش‌فرض پروژه)'

    @admin.display(description='پیش‌نمایش تصویر OG')
    def og_image_preview(self, obj):
        if obj and obj.og_default_image:
            return format_html(
                '<img src="{}" alt="og" '
                'style="max-height:64px;max-width:220px;border-radius:8px">',
                obj.og_default_image.url,
            )
        return '— خالی (تصویر پیش‌فرض پروژه)'

    def has_add_permission(self, request):
        # Singleton: only one row may ever exist.
        if SiteSettings.objects.exists():
            return False
        return super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def response_add(self, request, obj, post_url_continue=None):
        # Always return to the changelist after creating the singleton.
        from django.http import HttpResponseRedirect
        from django.urls import reverse

        return HttpResponseRedirect(
            reverse('admin:core_sitesettings_changelist'),
        )


@admin.register(LandingFeature)
class LandingFeatureAdmin(SuperuserOnlyAdmin):
    list_display = ('title', 'icon', 'sort_order', 'is_active')
    list_editable = ('sort_order', 'is_active')
    list_display_links = ('title',)
    search_fields = ('title', 'text')
    ordering = ('sort_order', 'id')


@admin.register(LandingFAQ)
class LandingFAQAdmin(SuperuserOnlyAdmin):
    list_display = ('question', 'sort_order', 'is_active')
    list_editable = ('sort_order', 'is_active')
    list_display_links = ('question',)
    search_fields = ('question', 'answer')
    ordering = ('sort_order', 'id')
