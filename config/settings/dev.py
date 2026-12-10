"""Development settings — used by ``python manage.py`` by default."""
from .base import *  # noqa: F401,F403

# Honour .env so switching DEBUG / SMS providers works locally too.
DEBUG = config('DEBUG', default=True, cast=bool)  # noqa: F405

ALLOWED_HOSTS = [
    'localhost',
    '127.0.0.1',
    '[::1]',
    '.localhost',  # tenant subdomains: rosta.localhost:8000
    'testserver',
]

# E-mail is printed to the console during development.
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# OTP provider comes from .env: console (dev) or smsir_template (real SMS).
SMS_PROVIDER = config('SMS_PROVIDER', default='console')  # noqa: F405

# ZarinPal sandbox until a real merchant id is configured.
ZARRINPAL_MODE = 'sandbox'

# Show a friendly warning instead of a 500 when DEBUG=True templates break.
DEBUG_PROPAGATE_EXCEPTIONS = False

# Remember: static files are served directly by runserver when DEBUG=True.
