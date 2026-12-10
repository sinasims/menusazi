"""Base settings shared by every environment.

All monetary amounts in the whole platform are stored and processed in
**Toman** (DecimalField, 0 decimal places) — see the PRD rule about a single,
explicit currency unit.
"""
from pathlib import Path

from celery.schedules import crontab
from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# --------------------------------------------------------------------- #
# Core
# --------------------------------------------------------------------- #
SECRET_KEY = config('SECRET_KEY', default='dev-only-insecure-key-change-me')
DEBUG = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost,127.0.0.1', cast=Csv())
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())

# Base domain used for tenant subdomains: <store-slug>.<BASE_DOMAIN>
BASE_DOMAIN = config('BASE_DOMAIN', default='localhost')
# Optional port appended to generated menu/QR URLs (local dev only).
MENU_PORT = config('MENU_PORT', default='')

# Branding (can be overridden from env / settings without touching code).
# These are only the fallback: admin > SiteSettings wins, then .env, then
# these defaults — so they must already carry the current brand.
BRAND_NAME = config('BRAND_NAME', default='منوسازی')
BRAND_NAME_LATIN = config('BRAND_NAME_LATIN', default='MenuSazi')
BRAND_TAGLINE = config(
    'BRAND_TAGLINE',
    default='سامانه منوی دیجیتال، سفارش و مدیریت کافه و رستوران',
)

# Public social profiles used for SEO structured data (schema.org sameAs).
# Accepts a full URL or a bare handle; leave empty to omit the profile.
SOCIAL_INSTAGRAM = config('SOCIAL_INSTAGRAM', default='')
SOCIAL_TWITTER = config('SOCIAL_TWITTER', default='')
SOCIAL_LINKEDIN = config('SOCIAL_LINKEDIN', default='')
SOCIAL_TELEGRAM = config('SOCIAL_TELEGRAM', default='')
SOCIAL_YOUTUBE = config('SOCIAL_YOUTUBE', default='')

# --------------------------------------------------------------------- #
# Applications
# --------------------------------------------------------------------- #
INSTALLED_APPS = [
    'daphne',  # required before staticfiles so Channels can serve WebSockets via runserver
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third party
    'rest_framework',
    'channels',
    # Project apps
    'apps.core',
    'apps.accounts',
    'apps.tenants',
    'apps.subscriptions',
    'apps.themes',
    'apps.catalog',
    'apps.tables',
    'apps.orders',
    'apps.notifications',
    'apps.audit',
    'apps.dashboard',
    'apps.platform',
    'apps.api',
    # PRD 13–21: operations modules
    'apps.inventory',
    'apps.discounts',
    'apps.delivery',
    'apps.loyalty',
    'apps.analytics',
    'apps.assistant',
    'apps.blog',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # Must stay right after SecurityMiddleware: it post-processes the rendered
    # HTML (nonce stamping) before the rest of the response pipeline runs.
    'apps.core.middleware.ContentSecurityPolicyMiddleware',
    'apps.core.middleware.SecurityHeadersMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'apps.tenants.middleware.CurrentStoreMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.core.context_processors.branding',
                'apps.core.context_processors.seo_context',
                'apps.tenants.context_processors.current_store',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# WebSocket channel layer (PRD section 17). Each store gets its own group.
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {
            # RESP2 keeps compatibility with older local Redis servers.
            'hosts': [{
                'address': config('REDIS_URL', default='redis://127.0.0.1:6379/1'),
                'protocol': 2,
            }],
        },
    },
}

# --------------------------------------------------------------------- #
# Database — MySQL from day one (PRD section 2)
# --------------------------------------------------------------------- #
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': config('DB_NAME', default='cafe_saas'),
        'USER': config('DB_USER', default='root'),
        'PASSWORD': config('DB_PASSWORD', default=''),
        'HOST': config('DB_HOST', default='127.0.0.1'),
        'PORT': config('DB_PORT', default='3306'),
        'CONN_MAX_AGE': config('CONN_MAX_AGE', default=60, cast=int),
        'OPTIONS': {
            'charset': 'utf8mb4',
            'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
        },
        'TEST': {
            'CHARSET': 'utf8mb4',
            'COLLATION': 'utf8mb4_persian_ci',
        },
    }
}

# --------------------------------------------------------------------- #
# Auth / users
# --------------------------------------------------------------------- #
AUTH_USER_MODEL = 'accounts.User'
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LOGIN_URL = '/auth/login/'
LOGIN_REDIRECT_URL = '/dashboard/'
LOGOUT_REDIRECT_URL = '/'

# --------------------------------------------------------------------- #
# Internationalization
# --------------------------------------------------------------------- #
LANGUAGE_CODE = 'fa'
TIME_ZONE = 'Asia/Tehran'
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------- #
# Static & media
# --------------------------------------------------------------------- #
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
    },
}

# --------------------------------------------------------------------- #
# Default primary key field type
# --------------------------------------------------------------------- #
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# --------------------------------------------------------------------- #
# Sessions / cookies
# --------------------------------------------------------------------- #
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14  # 2 weeks
SESSION_SAVE_EVERY_REQUEST = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# --------------------------------------------------------------------- #
# Content-Security-Policy (apps/core/middleware.py)
# --------------------------------------------------------------------- #
# 'report-only' -> violations are POSTed to CSP_REPORT_URI and logged, but
#                  nothing is blocked. Use this first and read the reports.
# 'enforce'     -> violations are blocked. Set CSP_MODE=enforce in .env once
#                  the report window has been clean.
# 'off'         -> no header at all (troubleshooting only).
CSP_MODE = config('CSP_MODE', default='report-only')
CSP_REPORT_URI = '/csp-report/'

# --------------------------------------------------------------------- #
# Permissions-Policy (apps/core/middleware.py::SecurityHeadersMiddleware)
# --------------------------------------------------------------------- #
# Every feature listed is verified unused by this codebase — see
# scripts/security_audit.py, which re-checks that. The three exceptions are
# explicitly allowed:
#   clipboard-write  -> the "copy menu link" buttons (csp-actions.js)
#   web-share        -> navigator.share on the receipt / order-status pages
#   xr-spatial-tracking -> model-viewer AR ("view in your space")
PERMISSIONS_POLICY = (
    'accelerometer=(), browsing-topics=(), camera=(), clipboard-read=(), '
    'display-capture=(), encrypted-media=(), geolocation=(), gyroscope=(), '
    'hid=(), magnetometer=(), microphone=(), payment=(), '
    'picture-in-picture=(), serial=(), usb=(), '
    'clipboard-write=(self), web-share=(self), xr-spatial-tracking=(self)'
)

# --------------------------------------------------------------------- #
# Django REST Framework
# --------------------------------------------------------------------- #
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticatedOrReadOnly',
    ],
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
        'rest_framework.renderers.BrowsableAPIRenderer',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 50,
    'DATETIME_FORMAT': '%Y-%m-%dT%H:%M:%S%z',
    # Every API endpoint is throttled; auth/catalog get their own scopes.
    'DEFAULT_THROTTLE_CLASSES': [
        'apps.api.throttling.APIRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'api': config('RATE_API', default='120/hour'),
        'otp': config('RATE_OTP', default='30/hour'),
        'order': config('RATE_ORDER', default='30/hour'),
    },
}

# --------------------------------------------------------------------- #
# Rate limits for web views and OTP services (PRD 26). DRF scopes above.
# --------------------------------------------------------------------- #
RATE_LIMITS = {
    # OTP limits - strict: 3 requests per 10 min per IP/phone
    'otp_request': (3, 600),      # per IP + per phone; OTP service also caps per phone/hour
    'otp_verify': (5, 600),       # per IP; each challenge also caps at 5 tries
    # Login page itself - prevent brute force on the page
    'login_page': (10, 600),      # per IP, 10 requests per 10 min
    'order_create': (20, 3600),   # per IP
    'order_phone': (10, 3600),    # per phone, prevents rotating-IP abuse
    'coupon_validate': (30, 3600),  # per IP, read-only checks for the checkout sheet
    'stock_check': (120, 3600),   # per IP, read-only cart snapshot (sheet/visibility/checkout)
    'reservation_create': (20, 3600),
    'reservation_phone': (10, 3600),
    'payment_recheck': (30, 3600),
    'review_submit': (30, 3600),   # per IP; one order+product row is reused
    'csp_report': (120, 600),      # per IP; browsers may batch reports
}

# --------------------------------------------------------------------- #
# Caching — locmem for single-process dev, Redis when CACHE_URL is provided.
# --------------------------------------------------------------------- #
CACHE_URL = config('CACHE_URL', default='')
if CACHE_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': CACHE_URL,
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'menusazi-default',
        }
    }

# --------------------------------------------------------------------- #
# Celery (eager by default so tasks run inline during phase 1)
# --------------------------------------------------------------------- #
CELERY_BROKER_URL = config('CELERY_BROKER_URL', default='redis://127.0.0.1:6379/0')
CELERY_TASK_ALWAYS_EAGER = config('CELERY_TASK_ALWAYS_EAGER', default=True, cast=bool)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TIMEZONE = TIME_ZONE

# Periodic recovery: lost callbacks are healed by re-verifying the saved
# authority. Runs only when a worker/beat is active (EAGER mode ignores beat).
CELERY_BEAT_SCHEDULE = {
    'recheck-order-payments': {
        'task': 'orders.recheck_stale_payments',
        'schedule': 120.0,
        'kwargs': {'older_than_minutes': 2, 'limit': 50},
    },
    'release-expired-unpaid-orders': {
        'task': 'orders.release_expired_unpaid_orders',
        'schedule': 300.0,
        'kwargs': {'older_than_minutes': 10, 'limit': 50},
    },
    'recheck-subscription-payments': {
        'task': 'subscriptions.recheck_unknown_attempts',
        'schedule': 120.0,
        'kwargs': {'older_than_minutes': 2, 'limit': 50},
    },
    # PRD 26: encrypted database + media backup every night at 03:00 Tehran.
    'encrypted-nightly-backup': {
        'task': 'core.backup_database',
        'schedule': crontab(hour=3, minute=0),
    },
    # Orphan media (replaced/abandoned uploads) — after the nightly backup,
    # with a 48 h grace period so nothing fresh is ever touched.
    'cleanup-orphan-media': {
        'task': 'core.cleanup_orphan_media',
        'schedule': crontab(hour=4, minute=30),
        'kwargs': {'grace_minutes': 48 * 60},
    },
}

# --------------------------------------------------------------------- #
# External services (all keys stay out of source code)
# --------------------------------------------------------------------- #
# Fernet key for encrypted backups — generate once, keep only in .env.
BACKUP_KEY = config('BACKUP_KEY', default='')

# SMS: "console" prints the OTP to the runserver log during development.
SMS_PROVIDER = config('SMS_PROVIDER', default='console')
SMSIR_API_KEY = config('SMSIR_API_KEY', default='')
SMSIR_SENDER = config('SMSIR_SENDER', default='')
SMSIR_TEMPLATE_ID = config('SMSIR_TEMPLATE_ID', default='')
SMSIR_OTP_PARAM = config('SMSIR_OTP_PARAM', default='code')
OTP_TTL_SECONDS = config('OTP_TTL_SECONDS', default=120, cast=int)

# Order notifications: SMS.ir template registered by the platform owner,
# plus one Telegram bot shared by the platform (each store sets its chat ID).
SMSIR_ORDER_TEMPLATE_ID = config('SMSIR_ORDER_TEMPLATE_ID', default='')
TELEGRAM_BOT_TOKEN = config('TELEGRAM_BOT_TOKEN', default='')
TELEGRAM_BOT_USERNAME = config('TELEGRAM_BOT_USERNAME', default='')
TELEGRAM_API_BASE = config('TELEGRAM_API_BASE', default='https://api.telegram.org')

# ZarinPal (subscription checkout)
ZARRINPAL_MERCHANT_ID = config('ZARRINPAL_MERCHANT_ID', default='')
ZARRINPAL_MODE = config('ZARRINPAL_MODE', default='sandbox')  # sandbox | production
ZARRINPAL_CALLBACK_URL = config('ZARRINPAL_CALLBACK_URL', default='')

# --------------------------------------------------------------------- #
# Logging & production monitoring
# --------------------------------------------------------------------- #
LOG_DIR = BASE_DIR / 'logs'
LOG_DIR.mkdir(parents=True, exist_ok=True)

LOG_LEVEL = config('LOG_LEVEL', default='INFO')
# 'plain' for humans, 'json' for log shippers (Loki / CloudWatch / ELK).
LOG_FORMAT = config('LOG_FORMAT', default='plain')
# Comma-separated addresses notified by email whenever an ERROR is logged
# (production needs EMAIL_BACKEND=smtp + SMTP_* settings). Empty = disabled.
ADMIN_EMAILS = config('ADMIN_EMAILS', default='', cast=Csv())
ADMINS = [('Ops', address) for address in ADMIN_EMAILS]

_LOG_FORMATTER = 'json' if LOG_FORMAT == 'json' else 'verbose'
_ROOT_HANDLERS = ['console', 'file', 'error']
if ADMIN_EMAILS:
    _ROOT_HANDLERS.append('mail_admins')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{asctime}] {levelname} {name} {message}',
            'style': '{',
        },
        'json': {'()': 'config.logformats.JsonFormatter'},
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': _LOG_FORMATTER,
        },
        # Everything (INFO and up), rotated at 5 MB.
        'file': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': LOG_DIR / 'django.log',
            'maxBytes': 5 * 1024 * 1024,
            'backupCount': 3,
            'encoding': 'utf-8',
            'formatter': _LOG_FORMATTER,
        },
        # Errors only — the file an operator tails first.
        'error': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': LOG_DIR / 'error.log',
            'level': 'ERROR',
            'maxBytes': 5 * 1024 * 1024,
            'backupCount': 5,
            'encoding': 'utf-8',
            'formatter': _LOG_FORMATTER,
        },
        # Optional email alerting, only when ADMIN_EMAILS is configured.
        **({
            'mail_admins': {
                'class': 'django.utils.log.AdminEmailHandler',
                'level': 'ERROR',
                'include_html': False,
            }
        } if ADMIN_EMAILS else {}),
    },
    'root': {
        'handlers': _ROOT_HANDLERS,
        'level': LOG_LEVEL,
    },
    'loggers': {
        'apps': {'level': 'INFO', 'propagate': True},
        # Unhandled request failures (500s) land in error.log + admin email.
        'django.request': {'level': 'ERROR', 'propagate': True},
        'django.security': {'level': 'WARNING', 'propagate': True},
    },
}
