"""OTP generation / verification with hashing, expiry and rate limits."""
import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.ratelimit import RateLimitExceeded, consume

from .models import OTPChallenge, normalize_phone
from .sms import send_otp

MAX_SENDS_PER_PHONE_PER_HOUR = 3
MAX_SENDS_PER_IP_PER_HOUR = 10
MAX_VERIFY_ATTEMPTS = 5

logger = logging.getLogger(__name__)


def _guard_rate_limit(scope, identity):
    """Translate a cache rate-limit hit into the user-facing OTP error."""
    try:
        consume(scope, identity or 'unknown')
    except RateLimitExceeded as exc:
        raise RateLimited(str(exc)) from exc


class OTPError(Exception):
    """Base class for user-facing OTP failures (message is Persian)."""


class InvalidPhone(OTPError):
    pass


class RateLimited(OTPError):
    pass


class InvalidOTP(OTPError):
    pass


def _hash_code(salt: str, phone: str, code: str) -> str:
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, f'{salt}:{phone}:{code}'.encode(), hashlib.sha256).hexdigest()


def request_otp(raw_phone: str, purpose: str, ip: str | None = None) -> tuple[OTPChallenge, str]:
    """Create and send an OTP challenge. Returns (challenge, plain_code)."""
    phone = normalize_phone(raw_phone)
    if not (phone.startswith('09') and len(phone) == 11 and phone.isdigit()):
        raise InvalidPhone('شماره موبایل معتبر وارد کنید (مثال: 09121234567).')
    _guard_rate_limit('otp_request', ip)
    _guard_rate_limit('otp_request', f'phone:{phone}')

    now = timezone.now()
    one_hour_ago = now - timedelta(hours=1)

    if OTPChallenge.objects.filter(phone=phone, purpose=purpose, created_at__gte=one_hour_ago).count() >= MAX_SENDS_PER_PHONE_PER_HOUR:
        raise RateLimited('بیش از ۳ بار کد درخواست کرده‌اید؛ لطفاً کمی بعد تلاش کنید.')
    if ip and OTPChallenge.objects.filter(ip=ip, created_at__gte=one_hour_ago).count() >= MAX_SENDS_PER_IP_PER_HOUR:
        raise RateLimited('درخواست‌ها از این آدرس زیاد بوده است؛ لطفاً کمی بعد تلاش کنید.')

    code = f'{secrets.randbelow(900000) + 100000}'
    salt = secrets.token_urlsafe(16)
    challenge = OTPChallenge.objects.create(
        phone=phone,
        purpose=purpose,
        code_hash=_hash_code(salt, phone, code),
        salt=salt,
        expires_at=now + timedelta(seconds=settings.OTP_TTL_SECONDS),
        ip=ip,
    )
    try:
        exposed = send_otp(phone, code, purpose)
    except OTPError:
        challenge.delete()
        raise
    except Exception:
        # Provider/network errors must be user-facing, never a 500 on /auth/.
        challenge.delete()
        logger.exception('SMS provider failed while sending OTP to %s', phone)
        raise OTPError(
            'ارسال کد تأیید با مشکل مواجه شد؛ لطفاً کمی بعد دوباره تلاش کنید.'
        ) from None
    # Only console provider exposes the code; real providers return None.
    return challenge, exposed or ''


def get_or_create_user_by_phone(raw_phone: str):
    """Return (user, created) for a verified phone; user has no usable password."""
    from django.contrib.auth import get_user_model

    phone = normalize_phone(raw_phone)
    User = get_user_model()
    try:
        return User.objects.get(phone=phone), False
    except User.DoesNotExist:
        user = User(phone=phone)
        user.set_unusable_password()
        user.save()
        return user, True


def activate_invited_memberships(user) -> int:
    """A verified phone accepts every pending store invitation at once.

    The invite form promises that logging in with the same phone activates
    access; this is the missing half of that flow (PRD 4.6).
    """
    from apps.tenants.models import Store, StoreMembership

    return StoreMembership.objects.filter(
        user=user, status=StoreMembership.Status.INVITED,
        store__status=Store.Status.ACTIVE,
    ).update(status=StoreMembership.Status.ACTIVE)


def safe_next_url(url: str | None) -> str | None:
    """Only allow local redirects (prevents open-redirect phishing)."""
    if url and url.startswith('/') and not url.startswith('//') and not url.startswith('/\\'):
        return url
    return None


def verify_otp(raw_phone: str, code: str, purpose: str, ip=None) -> OTPChallenge:
    """Consume a valid OTP challenge or raise InvalidOTP."""
    phone = normalize_phone(raw_phone)
    code = (code or '').strip()
    _guard_rate_limit('otp_verify', ip)
    _guard_rate_limit('otp_verify', f'phone:{phone}')

    with transaction.atomic():
        challenge = (
            OTPChallenge.objects.select_for_update()
            .filter(phone=phone, purpose=purpose, consumed_at__isnull=True)
            .order_by('-created_at')
            .first()
        )
        if challenge is None or challenge.expires_at <= timezone.now():
            raise InvalidOTP('کد منقضی شده است؛ کد جدیدی درخواست کنید.')
        if challenge.attempts >= MAX_VERIFY_ATTEMPTS:
            raise InvalidOTP('تعداد تلاش‌ها بیش از حد مجاز بود؛ کد جدیدی درخواست کنید.')

        expected = challenge.code_hash
        given = _hash_code(challenge.salt, phone, code)
        if not hmac.compare_digest(expected, given):
            challenge.attempts += 1
            challenge.save(update_fields=['attempts'])
            remaining = MAX_VERIFY_ATTEMPTS - challenge.attempts
            raise InvalidOTP(
                'کد واردشده درست نیست.'
                + (f' {remaining} تلاش باقی مانده است.' if remaining > 0 else '')
            )

        challenge.consumed_at = timezone.now()
        challenge.save(update_fields=['consumed_at'])
        return challenge
