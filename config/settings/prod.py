"""Production settings — export DJANGO_SETTINGS_MODULE=config.settings.prod."""
from .base import *  # noqa: F401,F403

DEBUG = False

SECRET_KEY = config('SECRET_KEY')  # noqa: F405 — required, no default
ALLOWED_HOSTS = config('ALLOWED_HOSTS', cast=Csv())  # noqa: F405
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())  # noqa: F405

SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=60 * 60 * 24 * 30, cast=int)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_REFERRER_POLICY = 'same-origin'
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'

# --------------------------------------------------------------------- #
# Headers emitted by apps/core/middleware.py (values in config/settings/base.py)
# --------------------------------------------------------------------- #
# SecurityMiddleware above already covers HSTS, X-Content-Type-Options,
# Referrer-Policy and Cross-Origin-Opener-Policy from the settings on this
# module. The two headers Django has no setting for are applied by
# SecurityHeadersMiddleware instead of only in Nginx, so they survive on every
# response regardless of which server terminates the connection:
#
#   Permissions-Policy                 -> settings.PERMISSIONS_POLICY
#   X-Permitted-Cross-Domain-Policies  -> 'none'
#
# Content-Security-Policy is built per request by ContentSecurityPolicyMiddleware.
# Production must set CSP_MODE=enforce in .env once /csp-report/ has been quiet
# for a while — base.py ships 'report-only' so a missed inline script can never
# take the site down on the first deploy. See deploy/nginx.conf.example for the
# one rule Nginx must follow: never send its own CSP header.

# Redis is mandatory in production: rate limits, Celery and the channel layer
# must be shared by every process. No eager tasks, no process-local counters.
CACHE_URL = config('CACHE_URL', default='redis://127.0.0.1:6379/2')
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': CACHE_URL,
    }
}
CELERY_BROKER_URL = config('CELERY_BROKER_URL', default='redis://127.0.0.1:6379/0')
CELERY_TASK_ALWAYS_EAGER = False

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.ManifestStaticFilesStorage',
    },
}

# Behind Nginx / Gunicorn — no debug email to console.
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'

# SMTP credentials stay in .env. Used for password-reset mail and for the
# ERROR alerts sent to ADMIN_EMAILS (see config/settings/base.py LOGGING).
EMAIL_HOST = config('EMAIL_HOST', default='')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)
DEFAULT_FROM_EMAIL = config(
    'DEFAULT_FROM_EMAIL', default='no-reply@localhost'
)
