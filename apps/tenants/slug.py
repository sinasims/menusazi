"""Subdomain slug rules (PRD 7: system slugs are reserved)."""
import re

RESERVED_SLUGS = frozenset({
    'admin', 'api', 'static', 'media', 'www', 'app', 'apps', 'blog', 'cdn',
    'dashboard', 'docs', 'help', 'mail', 'ftp', 'status', 'support', 'test',
    'dev', 'staging', 'manage', 'billing', 'auth', 'register', 'login',
    'logout', 'm', 'assets', 'public', 'internal', 'webmail', 'shop', 'store',
    'menu', 'cafe', 'restaurant', 'root', 'host', 'ns1', 'ns2',
})

SLUG_RE = re.compile(r'^[a-z0-9](?:[a-z0-9_-]{1,48}[a-z0-9])?$')


class InvalidSlug(Exception):
    pass


def validate_slug(slug: str) -> str:
    """Validate and normalize a tenant slug; raises InvalidSlug on problems."""
    slug = (slug or '').strip().lower()
    if not SLUG_RE.match(slug):
        raise InvalidSlug(
            'نامک باید فقط شامل حروف انگلیسی کوچک، عدد، خط تیره و زیرخط باشد '
            'و با حرف یا عدد شروع شود (۳ تا ۵۰ کاراکتر).'
        )
    if slug in RESERVED_SLUGS:
        raise InvalidSlug('این نامک رزرو شده است؛ نامک دیگری انتخاب کنید.')
    return slug
