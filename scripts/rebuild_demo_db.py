"""Recreate the local demo database from scratch (idempotent).

Usage:
    python scripts/rebuild_demo_db.py

Creates the MySQL database if missing, applies all migrations, then restores
the demo cafe (slug ``cafe``), users, menu, tables, subscription and settings.
Safe to re-run: existing rows are reused instead of duplicated.
"""
import os
import runpy
import sys
from datetime import timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

# --------------------------------------------------------------------------- #
# 1. Database + migrations
# --------------------------------------------------------------------------- #
db_config = settings.DATABASES['default']
import MySQLdb  # noqa: E402

connection = MySQLdb.connect(
    host=db_config['HOST'],
    port=int(db_config['PORT']),
    user=db_config['USER'],
    passwd=db_config['PASSWORD'],
)
with connection.cursor() as cursor:
    cursor.execute(
        f"CREATE DATABASE IF NOT EXISTS `{db_config['NAME']}` "
        'CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci'
    )
connection.close()
print(f'Database ready: {db_config["NAME"]}')

call_command('migrate', interactive=False, verbosity=1)

# --------------------------------------------------------------------------- #
# 2. Users
# --------------------------------------------------------------------------- #
from apps.accounts.models import User  # noqa: E402

admin, created = User.objects.get_or_create(
    phone='09111111111',
    defaults={
        'first_name': 'مدیر', 'last_name': 'سامانه',
        'is_staff': True, 'is_superuser': True,
    },
)
if created:
    admin.set_password('admin123456')
    admin.save(update_fields=['password'])
    print('Superuser: 09111111111 / admin123456')
else:
    print('Superuser already present: 09111111111')

owner, _ = User.objects.get_or_create(
    phone='09111517705', defaults={'first_name': 'مالک', 'last_name': 'کافه تست'}
)
staff_users = []
for phone, first_name in (
    ('09121231234', 'کارمند'),
    ('09333501960', 'کارمند'),
):
    user, _ = User.objects.get_or_create(phone=phone, defaults={'first_name': first_name})
    staff_users.append(user)

# --------------------------------------------------------------------------- #
# 3. Store + owner membership + theme + trial subscription
# --------------------------------------------------------------------------- #
from apps.tenants.models import Store, StoreMembership  # noqa: E402
from apps.tenants.services import create_store_with_owner  # noqa: E402

store = Store.objects.filter(slug='cafe').first()
if store is None:
    store = create_store_with_owner(
        user=owner,
        name='کافه تست',
        slug='cafe',
        business_type='cafe',
        phone='09111517705',
        city='تهران',
        address='تهران، خیابان نمونه، شماره ۱',
        email='info@menusazi.test',
        description=f'کافه نمونه برای نمایش منوی دیجیتال {settings.BRAND_NAME}.',
    )
    print('Demo store created: cafe')
else:
    print('Demo store already present: cafe')

StoreMembership.objects.update_or_create(
    store=store, user=owner,
    defaults={'role': StoreMembership.Role.OWNER, 'status': StoreMembership.Status.ACTIVE},
)
for user in staff_users:
    StoreMembership.objects.get_or_create(
        store=store, user=user,
        defaults={'role': StoreMembership.Role.STAFF, 'status': StoreMembership.Status.ACTIVE},
    )

Store.objects.filter(pk=store.pk).update(
    is_featured=True,
    sms_notifications_enabled=True,
    notification_phone='09111517705',
    telegram_notifications_enabled=True,
    telegram_chat_id='1344358432',
)
store.refresh_from_db()

# --------------------------------------------------------------------------- #
# 4. Subscription: 3-month plan with a 3000-SMS entitlement
# --------------------------------------------------------------------------- #
from apps.subscriptions.models import Subscription, SubscriptionPlan  # noqa: E402
from apps.subscriptions.services import get_current_subscription  # noqa: E402

plan, _ = SubscriptionPlan.objects.get_or_create(
    slug='3month',
    defaults={
        'name': 'اشتراک سه ماهه',
        'description': f'اشتراک سه ماهه {settings.BRAND_NAME} با ۳٬۰۰۰ پیامک.',
        'price': 1299000,
        'duration_days': 90,
        'is_active': True,
        'sort': 1,
        'features': ['منو و سفارشگذاری کامل', '۳٬۰۰۰ پیامک اطلاعرسانی'],
        'limits': {
            'staff': 10, 'custom_domain': True, 'sms_quota': 3000,
            'ai_quota': 500, 'hide_branding': True,
        },
    },
)

subscription = get_current_subscription(store) or Subscription.objects.filter(store=store).first()
now = timezone.now()
if subscription is None:
    subscription = Subscription(store=store, plan=plan)
subscription.plan = plan
subscription.status = Subscription.Status.ACTIVE
subscription.started_at = now
subscription.expires_at = now + timedelta(days=90)
subscription.auto_renew = False
subscription.cancelled_at = None
subscription.sms_quota_granted = 3000
subscription.sms_quota_used = 0
subscription.save()
print('Subscription: 3month / 3000 SMS')

# --------------------------------------------------------------------------- #
# 5. Menu + tables
# --------------------------------------------------------------------------- #
from apps.catalog.models import Category, Product  # noqa: E402
from apps.tables.models import Table  # noqa: E402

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
    print('Menu created: 2 categories / 5 products')

if not Table.objects.filter(store=store).exists():
    Table.objects.bulk_create([
        Table(store=store, name='۱', capacity=2, sort=1),
        Table(store=store, name='۲', capacity=4, sort=2),
        Table(store=store, name='۳', capacity=6, sort=3),
    ])
    print('Tables created: 3')

# Cut-out product images that ship with the repository.
image_map = {
    'اسپرسو': 'catalog/products/espresso.png',
    'کاپوچینو': 'catalog/products/cappuccino.png',
    'لاته': 'catalog/products/latte.png',
    'چیزکیک': 'catalog/products/cheesecake.png',
    'براونی': 'catalog/products/brownie.png',
}
for name, image_path in image_map.items():
    product = Product.objects.filter(store=store, name=name).first()
    if product and not product.image:
        product.image = image_path
        product.save(update_fields=['image'])

# Variants, modifier groups and the tiny demo GLB.
runpy.run_path(os.path.join(BASE_DIR, 'scripts', 'seed_menu_demo.py'), run_name='__main__')

# --------------------------------------------------------------------------- #
# 6. One demo order + one demo reservation
# --------------------------------------------------------------------------- #
from apps.orders.models import Order, OrderItem, Reservation  # noqa: E402

if not Order.objects.filter(store=store).exists():
    espresso = Product.objects.filter(store=store, name='اسپرسو').first()
    table = Table.objects.filter(store=store, name='۳').first()
    order = Order.objects.create(
        store=store,
        order_no=timezone.now().strftime('%y%m%d%H%M%S'),
        order_type=Order.OrderType.TABLE,
        table=table,
        customer_name='ژاله',
        phone='09111517705',
        items_amount=90000,
        total_amount=90000,
        payment_method=Order.PaymentMethod.COUNTER,
        payment_status=Order.PaymentStatus.UNPAID,
        status=Order.Status.AWAITING_ACCEPTANCE,
    )
    OrderItem.objects.create(
        order=order,
        product=espresso,
        product_name='اسپرسو',
        unit_price=45000,
        quantity=2,
        line_total=90000,
    )
    print('Demo order created: 1')

if not Reservation.objects.filter(store=store).exists():
    Reservation.objects.create(
        store=store,
        table=Table.objects.filter(store=store, name='۱').first(),
        customer_name='ژاله',
        phone='09111517705',
        reserve_date=timezone.now().date() + timedelta(days=1),
        reserve_time=timezone.now().time().replace(minute=0, second=0, microsecond=0),
        party_size=2,
        status=Reservation.Status.PENDING,
    )
    print('Demo reservation created: 1')

print('')
print('Demo database is ready.')
print(f'  Menu: http://127.0.0.1:8000/m/{store.slug}/')
print('  Login OTP: 09111111111 (admin), 09111517705 (owner), 09121231234 / 09333501960 (staff)')
