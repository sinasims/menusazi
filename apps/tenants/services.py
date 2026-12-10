"""Tenant-facing domain services."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

import jdatetime

_PERSIAN_TO_ENGLISH_DAY = {
    'شنبه': 'Saturday',
    'یکشنبه': 'Sunday',
    'دوشنبه': 'Monday',
    'سه‌شنبه': 'Tuesday',
    'چهارشنبه': 'Wednesday',
    'پنجشنبه': 'Thursday',
    'جمعه': 'Friday',
}


def store_menu_url(store, table_token=None):
    """Public URL of a store's menu (subdomain based, path fallback in dev)."""
    scheme = 'https' if not settings.DEBUG else 'http'
    port = ''
    if settings.DEBUG:
        menu_port = getattr(settings, 'MENU_PORT', '')
        if menu_port and str(menu_port) != '80':
            port = f':{menu_port}'
    url = f'{scheme}://{store.slug}.{settings.BASE_DOMAIN}{port}/'
    if table_token:
        url += f'?table={table_token}'
    return url


def is_open_now(store):
    """Check the store's working_hours JSON against the current Tehran time."""
    hours = store.working_hours or {}
    now = timezone.localtime()
    english_day = now.strftime('%A')
    persian_day = next(
        (p for p, e in _PERSIAN_TO_ENGLISH_DAY.items() if e == english_day), None
    )
    cfg = hours.get(persian_day) or {}
    if cfg.get('closed') or not cfg.get('open') or not cfg.get('close'):
        return False
    current = now.strftime('%H:%M')
    opening, closing = cfg['open'], cfg['close']
    if closing < opening:  # shifts that pass midnight
        return current >= opening or current < closing
    return opening <= current <= closing


@transaction.atomic
def create_store_with_owner(*, user, name, slug, business_type, phone,
                            city='', address='', email='', description='',
                            logo=None):
    """Create a store + owner membership + trial subscription + default theme."""
    from apps.subscriptions.services import start_trial
    from apps.themes.services import get_or_create_store_theme

    from .models import Store, StoreMembership

    store = Store.objects.create(
        name=name,
        slug=slug,
        business_type=business_type,
        phone=phone,
        city=city,
        address=address,
        email=email,
        description=description,
        logo=logo,
        status=Store.Status.ACTIVE,
    )
    StoreMembership.objects.create(
        store=store, user=user, role=StoreMembership.Role.OWNER,
        status=StoreMembership.Status.ACTIVE,
    )
    get_or_create_store_theme(store)
    start_trial(store)
    return store
