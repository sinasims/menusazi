"""Seed the default subscription plans (admin can edit them later)."""
from django.db import migrations

PLANS = [
    {
        'slug': 'trial',
        'name': 'پلن آزمایشی',
        'description': '۱۴ روز امکانات کامل برای شروع؛ بدون نیاز به پرداخت.',
        'price': 0,
        'duration_days': 14,
        'is_trial': True,
        'is_active': True,
        'sort': 0,
        'features': [
            '۳۰ محصول و ۱۰ دسته‌بندی',
            '۳ عضو تیم',
            'زیردامنه اختصاصی و کد QR',
            'شخصی‌سازی کامل ظاهر منو',
            '۵۰ پیامک اطلاع‌رسانی',
        ],
        'limits': {
            'products': 30,
            'categories': 10,
            'staff': 3,
            'custom_domain': False,
            'sms_quota': 50,
            'ai_quota': 20,
            'hide_branding': False,
        },
    },
    {
        'slug': 'monthly',
        'name': 'اشتراک ماهانه',
        'description': 'همه امکانات برای کافه و رستوران حرفه‌ای، پرداخت ماهانه.',
        'price': 499000,
        'duration_days': 30,
        'is_trial': False,
        'is_active': True,
        'sort': 1,
        'features': [
            'محصول و دسته‌بندی نامحدود',
            '۱۰ عضو تیم',
            'دامنه اختصاصی و کد QR قابل دانلود',
            'شخصی‌سازی کامل ظاهر منو',
            '۲٬۰۰۰ پیامک اطلاع‌رسانی',
            'حذف نشان «ساخته‌شده با منوسازی»',
            'گزارش‌های پیشرفته فروش',
        ],
        'limits': {
            'staff': 10,
            'custom_domain': True,
            'sms_quota': 2000,
            'ai_quota': 500,
            'hide_branding': True,
        },
    },
    {
        'slug': 'yearly',
        'name': 'اشتراک سالانه',
        'description': 'به‌صرفه‌ترین گزینه؛ ۲ ماه رایگان‌تر از پرداخت ماهانه.',
        'price': 5988000,
        'duration_days': 365,
        'is_trial': False,
        'is_active': True,
        'sort': 2,
        'features': [
            'همه امکانات پلن ماهانه',
            '۲۵ عضو تیم',
            '۲۴٬۰۰۰ پیامک اطلاع‌رسانی',
            'اولویت در پشتیبانی',
            'پرداخت سالانه به‌صرفه‌تر',
        ],
        'limits': {
            'staff': 25,
            'custom_domain': True,
            'sms_quota': 24000,
            'ai_quota': 6000,
            'hide_branding': True,
        },
    },
]


def seed_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model('subscriptions', 'SubscriptionPlan')
    for plan in PLANS:
        SubscriptionPlan.objects.update_or_create(slug=plan['slug'], defaults=plan)


def remove_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model('subscriptions', 'SubscriptionPlan')
    SubscriptionPlan.objects.filter(slug__in=[p['slug'] for p in PLANS]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('subscriptions', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_plans, remove_plans),
    ]
