"""Seed the built-in theme presets."""
from django.db import migrations

THEMES = [
    {
        'slug': 'classic',
        'name': 'گرم کلاسیک',
        'description': 'قهوه‌ای گرم و کهربایی؛ حال‌وهوای کافه‌های سنتی.',
        'defaults': {
            'primary_color': '#874e37',
            'accent_color': '#f59e0b',
            'dark_mode': 'auto',
            'font': 'vazirmatn',
        },
        'is_active': True,
        'sort': 0,
    },
    {
        'slug': 'minimal',
        'name': 'مینیمال',
        'description': 'سیاه و سفید با جزئیات سبز؛ برای فضای مدرن و تمیز.',
        'defaults': {
            'primary_color': '#1c1917',
            'accent_color': '#059669',
            'dark_mode': 'auto',
            'font': 'vazirmatn',
        },
        'is_active': True,
        'sort': 1,
    },
    {
        'slug': 'bold',
        'name': 'جسورانه',
        'description': 'رنگ‌های تند و پرانرژی؛ مناسب فست‌فود و برندهای جوان.',
        'defaults': {
            'primary_color': '#7c2d12',
            'accent_color': '#dc2626',
            'dark_mode': 'auto',
            'font': 'vazirmatn',
        },
        'is_active': True,
        'sort': 2,
    },
]


def seed_themes(apps, schema_editor):
    Theme = apps.get_model('themes', 'Theme')
    for theme in THEMES:
        Theme.objects.update_or_create(slug=theme['slug'], defaults=theme)


def remove_themes(apps, schema_editor):
    Theme = apps.get_model('themes', 'Theme')
    Theme.objects.filter(slug__in=[t['slug'] for t in THEMES]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('themes', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_themes, remove_themes),
    ]
