"""Context processors for the core app."""
from django.conf import settings

from apps.core.branding import (
    brand_name,
    brand_name_latin,
    brand_tagline,
    default_meta_description,
    get_site_settings,
)
from apps.core.seo import default_og_image_url, platform_organization


def branding(request):
    """Provide branding constants to all templates."""
    site = get_site_settings(request)
    return {
        'BRAND_NAME': brand_name(site),
        'BRAND_NAME_LATIN': brand_name_latin(site),
        'BRAND_TAGLINE': brand_tagline(site),
        'BRANDING_YEAR': getattr(settings, 'BRANDING_YEAR', '۱۴۰۳'),
    }


def seo_context(request):
    """Provide default SEO context for all templates.

    Views can override by passing their own 'seo_context' in the render context.
    """
    site = get_site_settings(request)
    return {
        'seo_context': {
            'type': 'website',
            'title': f'{brand_name(site)} — {brand_tagline(site)}',
            'description': default_meta_description(site),
            'url': request.build_absolute_uri(),
            'image': default_og_image_url(request, site),
            'image_alt': brand_name(site),
            'site_name': brand_name(site),
            'locale': 'fa_IR',
            'twitter_card': 'summary_large_image',
            **platform_organization(request, site),
        }
    }
