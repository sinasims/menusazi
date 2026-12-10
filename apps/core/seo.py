"""Helpers for building SEO structured data from real, configured values.

Platform branding/socials come from the ``SiteSettings`` singleton (admin),
falling back to ``settings`` (i.e. ``.env``). Nothing is invented: when no
social profile is configured, ``sameAs`` is simply omitted by the template.
"""
from django.conf import settings
from django.templatetags.static import static

from apps.core.branding import (
    brand_name,
    brand_name_latin,
    get_site_settings,
)

# SiteSettings field -> env setting -> canonical base for bare handles
_SOCIAL_FIELDS = (
    ('social_instagram', 'SOCIAL_INSTAGRAM', 'https://www.instagram.com/'),
    ('social_twitter', 'SOCIAL_TWITTER', 'https://x.com/'),
    ('social_linkedin', 'SOCIAL_LINKEDIN', 'https://www.linkedin.com/company/'),
    ('social_telegram', 'SOCIAL_TELEGRAM', 'https://t.me/'),
    ('social_youtube', 'SOCIAL_YOUTUBE', 'https://www.youtube.com/@'),
)


def _social_value(site, field, setting_name):
    if site is not None:
        value = (getattr(site, field, '') or '').strip()
        if value:
            return value
    return (getattr(settings, setting_name, '') or '').strip()


def _normalize_profile(value, base):
    """Return an absolute profile URL, or '' when the value is blank.

    Accepts either a full ``http(s)://`` URL or a bare handle such as
    ``kafeyar`` (a leading ``@`` is stripped).
    """
    value = (value or '').strip()
    if not value:
        return ''
    if value.startswith(('http://', 'https://')):
        return value
    return base + value.lstrip('@').strip('/')


def platform_same_as(site=None, request=None):
    """Return configured platform social profile URLs (may be empty)."""
    site = site if site is not None else get_site_settings(request)
    urls = []
    for field, setting_name, base in _SOCIAL_FIELDS:
        url = _normalize_profile(_social_value(site, field, setting_name), base)
        if url and url not in urls:
            urls.append(url)
    return urls


def twitter_site(site=None, request=None):
    """Return the configured X/Twitter handle as ``@handle`` (or '')."""
    site = site if site is not None else get_site_settings(request)
    value = _social_value(site, 'social_twitter', 'SOCIAL_TWITTER')
    if not value:
        return ''
    if value.startswith(('http://', 'https://')):
        handle = value.rstrip('/').rsplit('/', 1)[-1]
    else:
        handle = value
    handle = handle.lstrip('@').strip()
    return f'@{handle}' if handle else ''


def brand_logo_url(request, site=None):
    """Absolute URL of the uploaded brand logo, else the bundled default."""
    site = site if site is not None else get_site_settings(request)
    if site is not None and site.logo:
        return request.build_absolute_uri(site.logo.url)
    return request.build_absolute_uri(static('vendor/brand/logo.png'))


def default_og_image_url(request, site=None):
    """Absolute URL of the uploaded OG image, else the bundled default."""
    return og_image_url(request, site, fallback_static='vendor/brand/og-default.png')


def og_image_url(request, site=None, *, fallback_static='vendor/brand/og-default.png'):
    """Absolute OG image URL.

    Precedence: admin-uploaded ``og_default_image`` > ``fallback_static``.
    Page-specific defaults (landing/blog) pass their own fallback so the
    admin upload acts as a site-wide override.
    """
    site = site if site is not None else get_site_settings(request)
    if site is not None and site.og_default_image:
        return request.build_absolute_uri(site.og_default_image.url)
    return request.build_absolute_uri(static(fallback_static))


def platform_organization(request, site=None):
    """SEO context keys describing the platform organization."""
    site = site if site is not None else get_site_settings(request)
    phone = ''
    if site is not None:
        phone = (site.support_phone or '').strip()
    return {
        'organization_name': brand_name(site),
        'organization_alternate_name': brand_name_latin(site),
        'organization_url': request.build_absolute_uri('/'),
        'organization_logo': brand_logo_url(request, site),
        'organization_phone': phone,
        'organization_same_as': platform_same_as(site),
        'twitter_site': twitter_site(site),
        'static_logo_url': static('vendor/brand/logo.png'),
        'static_og_default_url': static('vendor/brand/og-default.png'),
        'default_image': default_og_image_url(request, site),
    }
