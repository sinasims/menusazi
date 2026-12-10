"""DRF throttles — every endpoint is limited, OTP also by phone number."""
from rest_framework.throttling import SimpleRateThrottle

from apps.accounts.models import normalize_phone


class APIRateThrottle(SimpleRateThrottle):
    scope = 'api'

    def get_cache_key(self, request, view):
        return self.cache_format % {
            'scope': self.scope, 'ident': self.get_ident(request),
        }


class OrderRateThrottle(SimpleRateThrottle):
    scope = 'order'

    def get_cache_key(self, request, view):
        return self.cache_format % {
            'scope': self.scope, 'ident': self.get_ident(request),
        }


class OTPRateThrottle(SimpleRateThrottle):
    """Throttle by phone (not just IP) so rotating IPs cannot spray codes."""

    scope = 'otp'

    def get_cache_key(self, request, view):
        raw = request.data.get('phone') if hasattr(request, 'data') else ''
        try:
            ident = normalize_phone(raw)
        except Exception:
            ident = ''
        ident = ident or self.get_ident(request)
        return self.cache_format % {'scope': self.scope, 'ident': ident}
