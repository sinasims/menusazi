"""Brand helpers: one source of truth for the public platform name.

Precedence: the ``SiteSettings`` singleton (editable in the admin) wins; any
blank field falls back to ``settings``, which in turn comes from ``.env``.
"""
from django.conf import settings

# Names used before branding became configurable. Older seeded rows may still
# contain them; public rendering maps them to the configured brand.
# Both ZWNJ and plain spellings appear in seeded/demo data.
# NOTE: only unambiguous brand spellings — a spaced form like 'کافه یار' is
# omitted on purpose because it also occurs in ordinary prose ('کافه یاران').
LEGACY_BRAND_NAMES = ('کافه‌یار', 'کافهیار')


def _legacy_names(current):
    """Legacy/alias names that should be mapped to the current brand."""
    names = list(LEGACY_BRAND_NAMES)
    env_name = (getattr(settings, 'BRAND_NAME', '') or '').strip()
    if env_name and env_name not in names and env_name != current:
        names.append(env_name)
    return names


def get_site_settings(request=None):
    """Return the ``SiteSettings`` singleton row, or ``None``.

    A ``request`` is memoised so one page render performs at most one query.
    """
    if request is not None:
        if hasattr(request, '_site_settings'):
            return request._site_settings

    from apps.core.models import SiteSettings

    obj = SiteSettings.objects.filter(pk=1).first()
    if request is not None:
        request._site_settings = obj
    return obj


def _value(site, field, fallback):
    if site is not None:
        value = getattr(site, field, '') or ''
        if value:
            return value
    return fallback


def brand_name(site=None, request=None):
    site = site if site is not None else get_site_settings(request)
    return _value(site, 'brand_name', settings.BRAND_NAME)


def brand_name_latin(site=None, request=None):
    site = site if site is not None else get_site_settings(request)
    return _value(site, 'brand_name_latin', settings.BRAND_NAME_LATIN)


def brand_tagline(site=None, request=None):
    site = site if site is not None else get_site_settings(request)
    return _value(site, 'brand_tagline', settings.BRAND_TAGLINE)


def default_meta_description(site=None, request=None):
    site = site if site is not None else get_site_settings(request)
    return _value(site, 'default_meta_description', brand_tagline(site))


def apply_brand(text, site=None, request=None):
    """Replace legacy brand mentions with the configured brand name."""
    if not text:
        return text
    current = brand_name(site, request)
    for legacy in _legacy_names(current):
        if legacy != current:
            text = text.replace(legacy, current)
    return text
