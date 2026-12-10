"""Resolve the current tenant (store) from the request host or URL path.

Resolution order (PRD section 7):
1. Path fallback: ``/m/<slug>/…`` — used in development and previews.
2. Subdomain: ``<slug>.<BASE_DOMAIN>``.
3. Custom verified domain: ``www.myrestaurant.ir``.
4. Platform host → no tenant.
"""
from django.conf import settings

from .models import Store, StoreDomain
from .slug import RESERVED_SLUGS


def _lookup_store(slug):
    return (
        Store.objects.filter(slug=slug)
        .exclude(status=Store.Status.ARCHIVED)
        .first()
    )


def _path_slug(request):
    path = request.path_info
    if not path.startswith('/m/'):
        return None
    rest = path[3:]
    slug = rest.split('/', 1)[0]
    return slug or None


class CurrentStoreMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.tenant = None
        request.tenant_missing = False

        store = None
        missing = False

        path_slug = _path_slug(request)
        if path_slug:
            store = _lookup_store(path_slug)
            missing = store is None
        else:
            try:
                host = request.get_host().split(':')[0].lower()
            except Exception:
                host = ''
            base = settings.BASE_DOMAIN.lower()

            if not host or host == base or host in {
                'localhost', '127.0.0.1', '[::1]', 'testserver',
            }:
                store = None
            elif host.endswith('.' + base):
                sub = host[: -(len(base) + 1)]
                if sub and '.' not in sub and sub not in RESERVED_SLUGS:
                    store = _lookup_store(sub)
                    missing = store is None
                # reserved subdomains (api.host, www.host…) stay platform routes
            else:
                # Custom domain → only verified domains resolve to a store.
                domain = (
                    StoreDomain.objects.filter(domain=host, verified_at__isnull=False)
                    .select_related('store')
                    .first()
                )
                if domain:
                    store = domain.store
                else:
                    missing = True

        request.tenant = store
        request.tenant_missing = missing
        return self.get_response(request)
