from django.contrib import admin

from .models import StoreTheme, Theme


@admin.register(Theme)
class ThemeAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'is_active', 'sort')
    prepopulated_fields = {'slug': ('name',)}


@admin.register(StoreTheme)
class StoreThemeAdmin(admin.ModelAdmin):
    list_display = ('store', 'primary_color', 'accent_color', 'font', 'dark_mode', 'published')
    list_filter = ('published', 'font', 'dark_mode')
    search_fields = ('store__name', 'store__slug')
    fieldsets = (
        ('فروشگاه', {'fields': ('store', 'theme')}),
        ('رنگ‌ها و فونت', {
            'fields': ('primary_color', 'accent_color', 'font', 'dark_mode'),
        }),
        ('تصاویر برندینگ', {
            'fields': ('logo', 'cover', 'favicon_ico', 'favicon_png', 'favicon_svg'),
            'classes': ('collapse',),
        }),
        ('محتوا و نمایش', {
            'fields': ('show_hero', 'show_about', 'show_hours', 'show_contact',
                       'show_search', 'show_best_sellers', 'show_branding'),
            'classes': ('collapse',),
        }),
        ('ترتیب بخش‌ها', {'fields': ('section_order',), 'classes': ('collapse',)}),
        ('وضعیت', {'fields': ('published',)}),
    )
