# منوسازی / MenuSazi — مستندات کامل پروژه

> **آخرین به‌روزرسانی:** ۲۰۲۶-۱۲-۱۰  
> **نسخه:** ۱.۰ (توسعه فعال)  
> **استک:** Django 6.1 + DRF 3.18 + Channels 4.3 + Redis + MariaDB (XAMPP) + Celery 5.6

---

## 📋 فهرست مطالب

1. [معرفی پروژه](#معرفی-پروژه)
2. [معماری و استک تکنولوژی](#معماری-و-استک-تکنولوژی)
3. [پیش‌نیازها و نصب](#پیش‌نیازها-و-نصب)
4. [متغیرهای محیطی (.env)](#متغیرهای-محیطی-env)
5. [اجرای پروژه](#اجرای-پروژه)
6. [دستورات پرکاربرد](#دستورات-پرکاربرد)
7. [ساختمان دایرکتوری‌ها](#ساختمان-دایرکتوری‌ها)
8. [ماژول‌های اصلی](#ماژول-اصلی)
9. [امنیت و CSP](#امنیت-و-csp)
10. [بک‌آپ و بازیابی](#بک‌آپ-و-بازیابی)
11. [PWA و Manifest](#pwa-و-manifest)
11. [Rate Limiting](#rate-limiting)
12. [ادمین جنگو](#ادمین-جنگو)
13. [تلگرام و اعلان‌ها](#تلگرام-و-اعلان‌ها)
14. [لاگ‌ها و مانیتورینگ](#لاگ-ها-و-مانیتورینگ)
15. [تست‌ها](#تست-ها)
16. [CI/CD](#cicd)
16. [عیب‌یابی رایج](#عیب‌یابی-رایج)

---

## 🎯 معرفی پروژه

**منوسازی** یک پلتفرم **SaaS چندمستأجری (Multi-tenant)** برای منوی دیجیتال کافه و رستوران است.

### قابلیت‌های کلیدی:
- **منوی دیجیتال عمومی** با QR کد برای هر میز
- **پنل داشبورد مدیر کافه** (مدیریت منو، سفارشات، میزها، رزرو)
- **پنل پلتفرم (سوپر ادمین)** برای مدیریت اشتراک‌ها، کافه‌ها، Билینگ
- **پرداخت آنلاین** (زرین‌پال سندباکس/پروداکشن)
- **اعلان‌های بلادرنگ** (WebSocket + Web Push + SMS + تلگرام)
- **بک‌آپ رمزگذاری شده روزانه** با ارسال به تلگرام
- **PWA** (نصب به عنوان اپلیکیشن، آفلاین، Share هدف)
- **Multi-tenant** با زیردامنه اختصاصی (`cafe.menusazi.ir`) یا دامنه سفارشی
- **RTL/فارسی** کامل با فونت وزیرمتن

---

## 🏗️ معماری و استک تکنولوژی

```
┌─────────────────────────────────────────────────────────────┐
│                      Client (Browser)                       │
│  PWA (Manifest + SW) │ WebSocket │ Web Share │ Web Push    │
└─────────────────────────┬───────────────────────────────────┘
                          │ HTTPS/WSS
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                     Nginx (Reverse Proxy)                   │
│  TLS Termination │ Static/Media │ Rate Limit │ CSP Header   │
└─────────────────────────┬───────────────────────────────────┘
                          │
          ┌───────────────┼───────────────┐
          ▼               ▼               ▼
┌──────────────┐  ┌──────────────┐  ┌──────────────┐
│  Django      │  │  Daphne      │  │  Celery      │
│  (ASGI)      │  │  (ASGI/WS)   │  │  Worker/Beat │
│  Port 8000   │  │  Port 8001   │  │  (Redis)     │
└──────────────┘  └──────────────┘  └──────────────┘
          │               │               │
          └───────────────┼───────────────┘
                          ▼
              ┌───────────────────────┐
              │     MariaDB           │
              │   (XAMPP - 3306)      │
              └───────────────────────┘
                          │
                          ▼
              ┌───────────────────────┐
              │     Redis             │
              │   (Cache/Channels/    │
              │    Celery Broker)     │
              └───────────────────────┘
```

### استک کامل:
| لایه | تکنولوژی | نسخه |
|------|-----------|------|
| **Web Framework** | Django | 6.1 |
| **API** | Django REST Framework | 3.18 |
| **Real-time** | Channels + Daphne | 4.3 |
| **Task Queue** | Celery + Redis | 5.6 / 7.x |
| **Database** | MariaDB (via mysqlclient) | 11.x |
| **Cache/Session** | Redis | 7.x |
| **Auth** | Phone + OTP (Session-based) | Custom |
| **Payments** | ZarinPal (Sandbox/Production) | - |
| **SMS** | SMS.ir (Template-based) | - |
| **Push** | Web Push (VAPID) + FCM | - |
| **Storage** | Local (Media/Backups) | - |
| **Frontend** | Vanilla JS + CSS (Tailwind-like) | ES6+ |
| **PWA** | Manifest + Service Worker | - |

---

## 📦 پیش‌نیازها و نصب

### سیستم‌عامل
- **توسعه:** Windows 10/11 (با XAMPP) یا Linux/macOS
- **پروداکشن:** Ubuntu 22.04+ / Debian 12+

### نرم‌افزارهای مورد نیاز
| ابزار | نسخه | نکته |
|------|------|------|
| Python | 3.13+ | پیشنهادی 3.13 |
| MariaDB/MySQL | 11.x / 8.x | XAMPP در ویندوز |
| Redis | 7.x | Windows: Memurai / WSL |
| Git | Latest | - |
| Node.js | 20+ | فقط برای buildهای پیش‌نهادی (اختیاری) |

### نصب در ویندوز (توسعه)
```bash
# 1. کلون پروژه
git clone <repo-url> MultitanentCafe3
cd MultitanentCafe3

# 2. محیط مجازی
python -m venv .venv
.\.venv\Scripts\activate

# 3. وابستگی‌ها
pip install --upgrade pip
pip install -r requirements.txt

# 4. XAMPP: MySQL روی پورت 3306 اجرا باشد
# دیتابیس cafe_saas بسازید (utf8mb4)

# 5. Redis: Memurai یا Docker/WSL روی پورت 6379

# 6. متغیرهای محیطی
copy .env.example .env
# ویرایش .env با مقادیر واقعی

# 7. مایگریشن و استاتیک
python manage.py migrate
python manage.py collectstatic

# 8. داده‌های پیش‌فرض (اختیاری)
python scripts/rebuild_demo_db.py
python scripts/seed_dev.py
```

### متغیرهای حیاتی در `.env`
```env
SECRET_KEY=your-very-long-random-secret-key
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1,.localhost
DB_NAME=cafe_saas
DB_USER=root
DB_PASSWORD=
DB_HOST=127.0.0.1
DB_PORT=3306
BASE_DOMAIN=localhost
BACKUP_KEY=your-fernet-key-from-generator
TELEGRAM_BOT_TOKEN=your-bot-token
TELEGRAM_BACKUP_BOT_TOKEN=backup-bot-token
TELEGRAM_BACKUP_CHAT_ID=-1001234567890
```

---

## 🚀 اجرای پروژه

### حالت توسعه (همزمان همه سرویس‌ها)
```bash
# اسکریپت یک‌جا (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\restart_services.ps1
```

این اسکریپت اجرا می‌کند:
1. Redis (Windows: Memurai)
2. Celery Worker (solo pool)
3. Celery Beat
4. Django Runserver روی پورت‌های 8000, 8001, 8005

### اجرای جداگانه (دیباگ)
```bash
# ترمینال 1: Redis
memurai.exe  # یا redis-server

# ترمینال 2: Celery Worker
celery -A config worker -l info --pool=solo

# ترمینال 3: Celery Beat
celery -A config beat -l info

# ترمینال 4: Daphne (ASGI + WebSocket)
daphne -b 127.0.0.1 -p 8000 config.asgi:application

# ترمینال 5: Runserver (فقط HTTP، بدون WS)
python manage.py runserver 8005
```

### آدرس‌های دسترسی
| سرویس | آدرس |
|-------|-------|
| لندینگ پیج | http://localhost:8005/ |
| منوی عمومی کافه | http://localhost:8005/m/cafe/ |
| پنل داشبورد مدیر کافه | http://localhost:8005/dashboard/ |
| پنل پلتفرم (سوپر ادمین) | http://localhost:8005/manage/ |
| ادمین جنگو (فقط سوپر‌یوزر) | http://localhost:8005/django-admin/ |
| API | http://localhost:8005/api/v1/ |
| Health Check | http://localhost:8005/health/ |

### کاربری پیش‌فرض (بعد از `seed_dev.py`)
| نقش | تلفن | رمز |
|-----|------|-----|
| سوپر ادمین پلتفرم | 09111111111 | admin123456 |
| مدیر کافه (cafe) | 09111111111 | admin123456 |

---

## ⚙️ دستورات پرکاربرد

### Django Management
```bash
# مایگریشن
python manage.py makemigrations
python manage.py migrate
python manage.py makemigrations --check --dry-run  # چکpending

# استاتیک
python manage.py collectstatic --noinput
python manage.py collectstatic --dry-run

# سوپر‌یوزر
python manage.py createsuperuser --phone 09111111111

# شل
python manage.py shell
python manage.py shell -c "from apps.catalog.models import Product; print(Product.objects.count())"

# چک‌ها
python manage.py check
python manage.py check --deploy  # برای پروداکشن
```

### داده‌ها
```bash
# بازسازی دیتابیس دمو (ایمن، ایدئم‌پتنت)
python scripts/rebuild_demo_db.py

# فقط داده‌های پایه
python scripts/seed_dev.py

# بک‌آپ روزانه (دستی)
python scripts/backup.py
python scripts/backup.py --verify backups/backup_20261210_030000.enc

# بازیابی بک‌آپ
python scripts/restore_backup.py backups/backup_20261210_030000.enc --confirm

# بک‌آپ روزانه با تلگرام (دستی)
python scripts/daily_backup.py
```

### Celery
```bash
# Worker
celery -A config worker -l info --pool=solo

# Beat
celery -A config beat -l info

# مانیتورینگ
celery -A config inspect ping
celery -A config inspect active
celery -A config control cancel_consumer <queue>
```

### بک‌آپ/بازیابی
```bash
# بک‌آپ
python scripts/backup.py

# تایید بک‌آپ
python scripts/backup.py --verify backups/backup_20261210_030000.enc

# بازیابی
python scripts/restore_backup.py backups/backup_20261210_030000.enc --confirm
```

### تبدیل عکس‌ها به WebP (یک‌بار)
```bash
python scripts/convert_images_to_webp.py
```

---

## 📁 ساختار دایرکتوری‌ها

```
MultitanentCafe3/
├── apps/                    # اپلیکیشن‌های Django
│   ├── accounts/            # احراز هویت (Phone + OTP)
│   ├── analytics/           # آنالیتیکس
│   ├── assistant/           # دستیار هوش مصنوعی
│   ├── audit/               # لاگ امنیتی/عملیات
│   ├── blog/                # وبلاگ پلتفرم
│   ├── catalog/             # منو/محصولات/دسته‌بندی
│   ├── core/                # هسته مشتركة (Security, Backup, SEO, Branding)
│   ├── delivery/            # پیک/مدیریت تحویل
│   ├── discounts/           # کوپن/تخفیف/وفاداری
│   ├── inventory/           # انبار/موجودی
│   ├── loyalty/             # امتیاز/وفاداری مشتری
│   ├── notifications/       # اعلان (Push/SMS/Telegram)
│   ├── orders/              # سفارش/پرداخت/پیک
│   ├── platform/            # پنل پلتفرم (سوپر ادمین)
│   ├── publicmenu/          # منوی عمومی (عمومی)
│   ├── subscriptions/       # اشتراک/بیلینگ/پلن
│   ├── tables/              # میز/رزرو/QR
│   ├── tenants/             # مستأجر/کافه/دامنه
│   └── themes/              # تم/برندینگ/فاوآیکون
├── config/                  # تنظیمات Django
│   ├── settings/
│   │   ├── base.py          # تنظیمات پایه
│   │   ├── dev.py           # توسعه
│   │   └── prod.py          # پروداکشن
│   ├── celery.py
│   ├── urls.py
│   └── wsgi.py / asgi.py
├── scripts/                 # اسکریپت‌های CLI/Cron
│   ├── backup.py            # بک‌آپ رمزگذاری شده
│   ├── daily_backup.py      # بک‌آپ + تلگرام
│   ├── restore_backup.py    # بازیابی
│   ├── rebuild_demo_db.py   # بازسازی دیتابیس دمو
│   ├── seed_dev.py          # داده‌های توسعه
│   ├── convert_images_to_webp.py
│   ├── restart_services.ps1 # راه‌اندازی کامل (PS)
│   └── *test.py             # تست‌های یکپارچه
├── static/                  # استاتیک‌ها (CSS/JS/Fonts/Images)
│   ├── src/                 # سورس JS/CSS ماژولار
│   ├── vendor/              # کتابخانه‌های شخص ثالث (GSAP, Quill)
│   ├── favicon/             # فاوآیکون‌ها (PWA)
│   └── dist/                # خروجی بیلد (Tailwind CSS)
├── templates/               # قالب‌های Django
│   ├── base.html            # پایه (لندینگ/داشبورد)
│   ├── dashboard/           # پنل مدیر کافه
│   ├── publicmenu/          # منوی عمومی
│   ├── auth/                # لاگین/OTP
│   └── core/                # Offline/Error/SEO
├── media/                   # آپلودهای کاربران (gitignore)
├── backups/                 # بک‌آپ‌های رمزگذاری شده (gitignore)
├── logs/                    # لاگ‌ها (gitignore)
├── staticfiles/             # خروجی collectstatic (gitignore)
├── .venv/                   # محیط مجازی (gitignore)
├── .env                     # متغیرهای محیطی (gitignore)
├── .env.example             # نمونه env
├── requirements.txt
├── manage.py
└── README.md (این فایل)
```

---

## 🧩 ماژول‌های اصلی

| اپ | وظیفه | مدل‌های کلیدی |
|----|-------|--------------|
| **accounts** | احراز هویت OTP | `User`, `OTPChallenge` |
| **tenants** | مستأجر/کافه/دامنه | `Store`, `StoreDomain`, `StoreMembership` |
| **catalog** | منو/دسته/محصول/تصویر | `Category`, `Product`, `ProductImage`, `ProductVariant` |
| **tables** | میز/QR/رزرو | `Table`, `TableSession`, `Reservation` |
| **orders** | سفارش/پرداخت/پیک | `Order`, `OrderItem`, `Payment`, `Courier` |
| **payments** | درگاه/پرداخت | `Payment`, `ZarinPalTransaction` |
| **subscriptions** | اشتراک/پلن/بیلینگ | `SubscriptionPlan`, `Subscription`, `Invoice` |
| **discounts** | کوپن/تخفیف | `Coupon`, `CouponUse` |
| **loyalty** | امتیاز/وفاداری | `CustomerProfile`, `LoyaltyEntry` |
| **delivery** | پیک/تحویل | `Courier`, `DeliveryOrder` |
| **tables** | رزرو میز | `Reservation`, `Table` |
| **themes** | تم/برندینگ/فاوآیکون | `Theme`, `StoreTheme` |
| **notifications** | Push/SMS/Telegram | `Notification`, `DeviceToken` |
| **analytics** | آمار/گزارش | `Event`, `Metric` |
| **audit** | لاگ امنیتی | `AuditLog` |
| **core** | هسته (Security, SEO, Branding, Backup) | `SiteSettings`, `LandingFeature` |

---

## 🔐 امنیت و CSP

### Content Security Policy (سخت‌گیرانه)
```python
# apps/core/middleware.py
# سیاست پیش‌فرض (report-only در توسعه، enforce در پروداکشن):
default-src 'self';
script-src 'self' 'nonce-<per-request>';
script-src-attr 'none';
style-src 'self' 'nonce-<per-request>';
style-src-attr 'unsafe-inline';
img-src 'self' data: blob:;
font-src 'self';
connect-src 'self' ws://<host> wss://<host>;
worker-src 'self' blob:;
child-src 'self' blob:;
media-src 'self' blob:;
manifest-src 'self';
object-src 'none';
base-uri 'self';
form-action 'self';
frame-ancestors 'none';
report-uri /csp-report/
```

### نکات کلیدی:
- **Nonce per-request** روی تمام `<script>` و `<style>` اینلاین
- **هیچ inline handler** (`onclick=...`) یا `javascript:` URI وجود ندارد
- تمام اکشن‌ها از طریق `data-*` attributes + `csp-actions.js` (delegated)
- `script-src-elem` حذف شده (از `script-src` پوشش داده میشه)
- `style-src-attr 'unsafe-inline'` فقط برای `style=""` attributes

### هدرهای امنیتی اضافه
```python
# apps/core/middleware.py -> SecurityHeadersMiddleware
Permissions-Policy: accelerator=(), camera=(), clipboard-read=(), ...
X-Permitted-Cross-Domain-Policies: none
```

### CSP Report Endpoint
```
POST /csp-report/  (rate-limited: 120/10min)
```
لاگ‌ها در `logs/error.log` با تگ `apps.core.csp`

---

## 💾 بک‌آپ و بازیابی

### بک‌آپ خودکار (Celery Beat)
```python
# config/settings/base.py
CELERY_BEAT_SCHEDULE = {
    'encrypted-nightly-backup': {
        'task': 'core.backup_database',
        'schedule': crontab(hour=3, minute=0),  # ساعت ۳ صبح
    },
}
```

### فایل‌های بک‌آپ
- **مکان:** `backups/backup_YYYYMMDD_HHMMSS.enc`
- **فرمت:** ZIP (db.json + media/) → Fernet (AES-128-CBC + HMAC)
- **شامل:** کل دیتابیس (ترک contenttypes/permissions/sessions) + کل `media/`
- **رمزگذاری:** Fernet (AES-128-CBC + HMAC-SHA256) با کلید ۳۲ بایتی

### دستورات
```bash
# بک‌آپ دستی
python scripts/backup.py

# تایید بک‌آپ (بدون استخراج)
python scripts/backup.py --verify backups/backup_20261210_030000.enc

# بازیابی (اخطار: دیتابیس فعلی بازنویسی میشه)
python scripts/restore_backup.py backups/backup_20261210_030000.enc --confirm

# بک‌آپ روزانه با تلگرام (دستی/کرون)
python scripts/daily_backup.py
```

### متغیرهای بک‌آپ در `.env`
```env
BACKUP_KEY=your-32-byte-fernet-key-base64
TELEGRAM_BACKUP_BOT_TOKEN=123456:ABC-DEF...
TELEGRAM_BACKUP_CHAT_ID=-1001234567890
```

### بازیابی (⚠️ مخرب)
```bash
# فقط در صورت اضطرار
python scripts/restore_backup.py backups/backup_20261210_030000.enc --confirm
```

---

## 📱 PWA و Manifest

### Manifest پویا
- **Platform:** `/site.webmanifest` → برند پلتفرم
- **Store:** `/m/<slug>/site.webmanifest` → برند کافه، scope `/m/<slug>/`

### قابلیت‌ها
- `display: standalone` (حالت اپلیکیشن، بدون نوار آدرس)
- `orientation: portrait-primary`
- Shortcuts: «سفارش آنلاین», «رزرو میز» (منو) / «منوی من», «سفارشات», «تنظیمات ظاهر» (پلتفرم)
- Share Target: دریافت اشتراک از اپ‌های دیگر
- Icons: 192x192, 512x512 (maskable) + Apple Touch Icon

### Service Worker (`static/src/sw.js`)
- Cache-first برای استاتیک
- Stale-while-revalidate برای صفحات منو
- Network-first برای API
- Push notifications (order status)
- Background sync (سفارش‌های آفلاین)
- Auto-update detection

### تگ‌های Meta (base.html)
```html
<link rel="manifest" href="{% url 'core:webmanifest' %}">
<meta name="theme-color" content="#6d4031">
<link rel="apple-touch-icon" sizes="180x180" href="...">
<meta name="google-ai" content="index,follow">
<meta name="bing-ai" content="index,follow">
<link rel="ai-txt" href="{% static 'ai.txt' %}">
<link rel="llms-txt" href="{% static 'llms.txt' %}">
```

---

## 🚦 Rate Limiting

### تنظیمات (`config/settings/base.py`)
```python
RATE_LIMITS = {
    'otp_request': (3, 600),      # ۳ درخواست / ۱۰ دقیقه (هر IP + هر تلفن)
    'otp_verify': (5, 600),       # ۵ تلاش / ۱۰ دقیقه
    'login_page': (10, 600),      # ۱۰ درخواست / ۱۰ دقیقه
    'order_create': (20, 3600),
    'order_phone': (10, 3600),
    'coupon_validate': (30, 3600),
    'stock_check': (120, 3600),
    'reservation_create': (20, 3600),
    'reservation_phone': (10, 3600),
    'payment_recheck': (30, 3600),
    'review_submit': (30, 3600),
    'csp_report': (120, 600),
}
```

### نحوه کار
- **Backend:** Redis (پروداکشن) / LocMem (توسعه)
- **Scope:** IP + Phone (برای OTP)
- **Header:** `X-RateLimit-Remaining`, `Retry-After` در پاسخ ۴۲۹
- **OTP Service:** دو لایه (صفحه لاگین + سرویس OTP)

---

## 👑 ادمین جنگو

### دسترسی
- **URL:** `/django-admin/` (نه `/admin/`)
- **فقط سوپر‌یوزر** (`is_superuser=True`)
- ستاف معمولی (`is_staff=True` بدون `is_superuser`) → **دسترسی نداره**

### مدل‌های ثبت‌شده
- تمام مدل‌های پروژه در `admin.site` ثبت شده
- `SiteSettings` → Singleton (فقط pk=1)
- `StoreTheme` → فاوآیکون سفارشی در تب «تصاویر برندینگ»

### سفارشی‌سازی
```python
# config/urls.py
class SuperuserOnlyAdminSite(admin.AdminSite):
    def has_permission(self, request):
        return request.user.is_active and request.user.is_superuser
```

---

## 🤖 تلگرام و اعلان‌ها

### ربات‌های تلگرام
| ربات | توکن | کاربرد |
|------|------|-------|
| **ربات اصلی** | `TELEGRAM_BOT_TOKEN` | اعلان سفارش، رزرو، پرداخت |
| **ربات بک‌آپ** | `TELEGRAM_BACKUP_BOT_TOKEN` | بک‌آپ روزانه + خطاها |

### تنظیم ربات بک‌آپ
```bash
# 1. @BotFather -> /newbot -> "MenuSazi Backup"
# 2. Token -> TELEGRAM_BACKUP_BOT_TOKEN
# 3. ربات رو به کانال/گروه اضافه کن یا بهش پیام بده
# 4. getUpdates -> chat_id -> TELEGRAM_BACKUP_CHAT_ID
```

### Webhook (اختیاری)
```python
# برای دریافت آپدیت‌های بلادرنگ
# در تنظیمات ربات: setWebhook -> https://menusazi.ir/telegram/webhook/
```

### قالب پیام بک‌آپ (تلگرام)
**فایل (Document):**
```
📦 بک‌آپ روزانه منوسازی
📅 تاریخ: 2026/12/10 03:00:00
📊 ردیف‌های دیتابیس: 1,234
📁 فایل‌های آرشیو: 56
💾 حجم فایل: 12.34 MB
🔐 رمزگذاری: Fernet (AES-128)
📂 مسیر: backup_20261210_030000.enc
```

**پیام خطاها:**
```
✅ هیچ خطایی در امروز ثبت نشده است.
یا
⚠️ ۵ خطا در 2026/12/10:
django.request: ۳ مورد
  [ERROR] Internal Server Error: /api/v1/orders/
apps.core.csp: ۲ مورد
  [WARNING] CSP violation: directive=script-src...
```

---

## 📊 لاگ‌ها و مانیتورینگ

### فایل‌های لاگ (`logs/`)
| فایل | محتوا | چرخش |
|------|-------|------|
| `django.log` | همه لاگ‌ها (INFO+) | ۵MB × ۳ |
| `error.log` | فقط ERROR | ۵MB × ۵ |
| `celery_worker.out/err` | استدآوت/خطای ورکر | - |
| `celery_beat.out/err` | استدآوت/خطای بی‌ت | - |
| `redis.out/err` | ردیس | - |

### فرمت لاگ
```python
# verbose (فایل)
[{asctime}] {levelname} {name} {message}

# json (Loki/ELK)
{"ts": "2026-12-10T14:30:45+03:30", "level": "ERROR", "logger": "django.request", "message": "..."}
```

### لاگرهای کلیدی
| لاگر | سطح | کاربرد |
|------|-----|-------|
| `apps` | INFO | لاگ‌های اپلیکیشن |
| `django.request` | ERROR | 500/404 |
| `django.security` | WARNING | CSRF/Host/Redirect |
| `apps.core.csp` | WARNING | نقض CSP |
| `apps.core.tasks` | INFO | بک‌آپ/تمیزکاری |

### دستورات لاگ
```bash
# خطاهای اخیر
Get-Content logs\error.log -Last 50 -Encoding UTF8

# نقض CSP
Select-String -Path logs\django.log -Pattern "apps.core.csp"

# لاگ‌های بک‌آپ
Select-String -Path logs\django.log -Pattern "backup_database"

# وب‌سوکت
Select-String -Path logs\django.log -Pattern "WebSocket"
```

---

## 🧪 تست‌ها

### اجرای کامل
```bash
powershell -ExecutionPolicy Bypass -File scripts\run_all_tests.ps1
```

### خروجی مورد انتظار
```
33/33 scripts passed.
```

### دسته‌بندی تست‌ها
| فایل | پوشش |
|------|-------|
| `a11y_test.py` | دسترسی‌پذیری |
| `analytics_test.py` | آنالیتیکس |
| `api_test.py` | API v1 |
| `checkout_modules_test.py` | چک‌اوت/پرداخت |
| `core_hardening_test.py` | امنیت/CSP |
| `customer_account_test.py` | حساب مشتری/OTP |
| `menu_ui_test.py` | UI منو/عکس/3D |
| `orders_panel_test.py` | پنل سفارشات |
| `security_test.py` | تست امنیتی |
| `websocket_test.py` | WebSocket/Channels |

### Security Audit
```bash
python scripts/security_audit.py
# 23/23 checks passed
```

---

## 🔄 CI/CD

### GitHub Actions (`.github/workflows/ci.yml`)
```yaml
# مراحل:
1. Checkout
2. Setup Python 3.13 + MariaDB + Redis
3. Install deps (pip cache)
4. Django checks + migrations check
5. Collectstatic
6. Rebuild demo DB + seed
6. Security Audit
7. Full Test Suite (33 scripts)
```

### پیش‌نیازهای پروداکشن
- Python 3.13+
- MariaDB 11+ / MySQL 8+
- Redis 7+
- Nginx + Daphne (systemd)
- Certbot (Let's Encrypt)
- Systemd services: daphne, celery-worker, celery-beat, redis

---

## 🐛 عیب‌یابی رایج

### ۱. Celery Worker بالا نمی‌آید
```bash
# چک ردیس
redis-cli ping  # باید PONG بده

# چک لاگ ورکر
Get-Content logs\celery_worker.err -Last 50

# ریست کامل
powershell -ExecutionPolicy Bypass -File scripts\restart_services.ps1
```

### ۲. WebSocket کار نمی‌کند
```bash
# چک Daphne روی پورت 8001
netstat -ano | findstr :8001

# چک ASGI config
# config/asgi.py باید ProtocolTypeRouter داشته باشه
```

### ۳. CSP Violations
```bash
# xem لاگ‌ها
Select-String -Path logs\django.log -Pattern "apps.core.csp"

# رایج‌ترین موارد:
# - inline script/style بدون nonce
# - external script/style (CDN)
# - javascript: URI
```

### ۴. بک‌آپ تلگرام ارسال نمیشه
```bash
# چک توکن/چت‌آیدی
curl "https://api.telegram.org/bot<TOKEN>/getMe"
curl "https://api.telegram.org/bot<TOKEN>/getChat?chat_id=<CHAT_ID>"

# چک سایز فایل (حداکثر ۵۰MB در تلگرام)
ls -lh backups/
```

### ۵. Rate Limit 429
```bash
# پاک‌سازی کش (توسعه)
python -c "from django.core.cache import cache; cache.clear()"

# یا صبر کنید (پنجره ۱۰ دقیقه)
```

### ۶. Static files 404
```bash
python manage.py collectstatic --noinput
# چک STATIC_ROOT / STATIC_URL در settings
```

### ۷. Migration conflicts
```bash
python manage.py makemigrations --merge
# یا reset (فقط توسعه):
python manage.py migrate --fake-initial
```

### ۸. WebSocket Timeout در تست‌ها
```bash
# افزایش timeout در pytest/playwright
# یا چک Channels layer (Redis)
```

---

## 📝 یادداشت‌های توسعه‌دهنده

### Adding New Model
```bash
# 1. Model در apps/<app>/models.py
# 2. Admin در apps/<app>/admin.py
# 3. Forms/Views/URLs
# 4. Migration
python manage.py makemigrations <app>
python manage.py migrate
# 5. Tests
```

### Adding New API Endpoint
```bash
# 1. Serializer در apps/api/serializers.py
# 2. ViewSet در apps/api/views.py
# 3. Router در apps/api/urls.py
# 4. Permission/Throttle در apps/api/throttling.py
```

### Adding Celery Task
```bash
# 1. Task در apps/<app>/tasks.py با @shared_task
# 2. Schedule در config/settings/base.py -> CELERY_BEAT_SCHEDULE
# 3. Test: celery -A config call core.my_task
```

### Security Checklist قبل از PR
- [ ] CSP nonce روی script/style جدید
- [ ] Rate limit در صورت نیاز
- [ ] Input validation در Form/Serializer
- [ ] SQL Injection check (ORM usage)
- [ ] XSS check (template autoescape)
- [ ] CSP report endpoint test
- [ ] Secrets در .env (نه کد)

---

## 📞 پشتیبانی و مشارکت

### گزارش باگ
1. Security Audit بگذارید: `python scripts/security_audit.py`
2. تست‌های مربوطه رو اجرا کنید
3. Issue با لاگ‌های کامل باز کنید

### محیط‌های پیشنهادی
| محیط | ابزار |
|------|------|
| Editor | VS Code + Python + Django extensions |
| Terminal | PowerShell 7+ / Windows Terminal |
| DB Client | DBeaver / TablePlus / HeidiSQL |
| API Test | Postman / HTTPie |
| Log Analysis | VS Code + log highlighter |

---

> **نکته مهم:** این مستند زنده است. با هر تغییر معماری/امنیت/فرآیند، این فایل را به‌روزرسانی کنید.

---

*مستندات منوسازی / MenuSazi — ساخته شده با ❤️ برای توسعه‌دهندگان*