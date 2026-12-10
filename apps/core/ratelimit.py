"""Cache-backed rate limiting shared by web views, DRF and OTP services (PRD 26).

Uses an atomic fixed window so several concurrent requests cannot slip past
the limit. The default cache is locmem in development and Redis in production,
which also makes the limit work across multiple Gunicorn workers.
"""
from django.conf import settings
from django.core.cache import cache


class RateLimitExceeded(Exception):
    """Raised when a client has exhausted its quota for a scope."""

    def __init__(self, message=None, retry_after=None):
        super().__init__(
            message or 'درخواستهای زیادی ارسال کردید؛ لطفاً کمی بعد تلاش کنید.'
        )
        self.retry_after = retry_after


def limit_for(scope):
    """Return ``(max_requests, window_seconds)`` for a named scope."""
    return settings.RATE_LIMITS.get(scope, (60, 3600))


def consume(scope, identity, *, amount=1):
    """Consume one token; raise :class:`RateLimitExceeded` when exhausted."""
    maximum, window = limit_for(scope)
    key = f'ratelimit:{scope}:{identity}'
    try:
        current = cache.incr(key, amount)
    except ValueError:
        cache.add(key, amount, window)
        current = cache.get(key) or amount
    if current > maximum:
        ttl = cache.ttl(key) if hasattr(cache, 'ttl') else window
        raise RateLimitExceeded(retry_after=max(1, ttl or window))
    return max(0, maximum - current)


def client_ip(request):
    """REMOTE_ADDR only — X-Forwarded-For is trivially spoofed by clients."""
    return request.META.get('REMOTE_ADDR') or 'unknown'


def rate_limit(request, scope, *, identity=None):
    """Convenience wrapper for Django views; raises on too many requests."""
    return consume(scope, identity or client_ip(request))
