"""Seed development data after a fresh migration (safe to re-run)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from apps.accounts.models import User  # noqa: E402
from apps.catalog.models import Category, Product  # noqa: E402
from django.conf import settings  # noqa: E402
from apps.tenants.models import Store  # noqa: E402
from apps.tenants.services import create_store_with_owner  # noqa: E402
from apps.tables.models import Table  # noqa: E402

PHONE = '09111111111'
PASSWORD = 'admin123456'
SLUG = 'cafe-test'

user, created = User.objects.get_or_create(
    phone=PHONE,
    defaults={'first_name': 'مدیر', 'last_name': 'سامانه', 'is_staff': True, 'is_superuser': True},
)
if created:
    user.set_password(PASSWORD)
    user.save(update_fields=['password'])
    print(f'Superuser created: {PHONE} / {PASSWORD}')
else:
    print(f'Superuser already exists: {PHONE}')

store = Store.objects.filter(slug=SLUG).first()
if store is None:
    store = create_store_with_owner(
        user=user,
        name='کافه تست',
        slug=SLUG,
        business_type='cafe',
        phone=PHONE,
        city='تهران',
        address='تهران، خیابان نمونه، شماره ۱',
        email='info@menusazi.test',
        description=f'کافه نمونه برای نمایش منوی دیجیتال {settings.BRAND_NAME}.',
    )
    store.is_featured = True
    store.save(update_fields=['is_featured'])
    print(f'Demo store created: {store.name} ({store.slug})')
else:
    print(f'Demo store already exists: {store.name} ({store.slug})')

if not Category.objects.filter(store=store).exists():
    coffee = Category.objects.create(store=store, name='قهوه', sort=1)
    dessert = Category.objects.create(store=store, name='دسر', sort=2)
    Product.objects.bulk_create([
        Product(store=store, category=coffee, name='اسپرسو', price=45000,
                description='اسپرسو دبل با دانه تازه برشته‌شده', tags=['محبوب'], sort=1),
        Product(store=store, category=coffee, name='کاپوچینو', price=65000,
                sale_price=55000, description='کاپوچینو کرمی با شیر کامل', sort=2),
        Product(store=store, category=coffee, name='لاته', price=70000,
                description='لاته نرم با فوم شیر', sort=3),
        Product(store=store, category=dessert, name='چیزکیک', price=89000,
                description='چیزکیک خانگی با بیسکویت کرکره', sort=1),
        Product(store=store, category=dessert, name='براونی', price=75000,
                description='براونی شکلاتی با گردو', stock=0, sort=2),
    ])
    print('Sample categories/products created.')

if not Table.objects.filter(store=store).exists():
    Table.objects.bulk_create([
        Table(store=store, name='۱', capacity=2, sort=1),
        Table(store=store, name='۲', capacity=4, sort=2),
        Table(store=store, name='۳', capacity=6, sort=3),
    ])
    print('Sample tables created.')
