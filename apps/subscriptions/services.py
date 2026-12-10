"""Subscription lifecycle + idempotent payment verification (PRD section 12)."""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_action
from apps.core.branding import brand_name

from .gateway import GatewayError, ZarinPalClient
from .models import (
    PaymentAttempt,
    Subscription,
    SubscriptionInvoice,
    SubscriptionPlan,
)

logger = logging.getLogger('apps.subscriptions')


class CheckoutError(Exception):
    """User-facing checkout failure (Persian message)."""


# --------------------------------------------------------------------------- #
# Trial & current subscription
# --------------------------------------------------------------------------- #
def start_trial(store):
    """Create the trial subscription for a brand-new store (idempotent)."""
    if store.subscriptions.exists():
        return None
    plan = SubscriptionPlan.objects.filter(is_trial=True, is_active=True).first()
    if plan is None:
        return None
    now = timezone.now()
    return Subscription.objects.create(
        store=store,
        plan=plan,
        status=Subscription.Status.TRIAL,
        started_at=now,
        expires_at=now + timedelta(days=plan.duration_days),
        sms_quota_granted=int(plan.limit_map.get('sms_quota') or 0),
    )


def get_current_subscription(store):
    """Latest subscription of the store; lazily marks past ones expired."""
    sub = (
        store.subscriptions.select_related('plan')
        .filter(status__in=[
            Subscription.Status.TRIAL,
            Subscription.Status.ACTIVE,
            Subscription.Status.PAST_DUE,
        ])
        .order_by('-expires_at')
        .first()
    )
    if sub is not None and sub.expires_at <= timezone.now():
        sub.status = Subscription.Status.EXPIRED
        sub.save(update_fields=['status'])
    return sub


def subscription_is_active(store) -> bool:
    sub = get_current_subscription(store)
    return bool(sub and sub.is_current)


# --------------------------------------------------------------------------- #
# Plan limits (soft enforcement — display + block on exceeding)
# --------------------------------------------------------------------------- #
class LimitExceeded(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


def check_limit(store, resource: str):
    """Raise LimitExceeded when the store's plan forbids more of ``resource``."""
    sub = get_current_subscription(store)
    if sub is None:
        raise LimitExceeded('هیچ اشتراکی برای فروشگاه فعال نیست؛ ابتدا اشتراک بخرید.')
    limit = sub.plan.limit_map.get(resource)
    if limit in (None, 0, -1):
        return  # unlimited (0 / -1 / missing all mean "no cap")
    used = {
        'products': store.products.count(),
        'staff': store.memberships.count(),
        'categories': store.categories.count(),
    }.get(resource)
    if used is None:
        return
    if used >= int(limit):
        labels = {'products': 'محصول', 'staff': 'کارمند', 'categories': 'دسته‌بندی'}
        label = labels.get(resource, resource)
        raise LimitExceeded(
            f'سقف تعداد {label} در پلن فعلی ({sub.plan.name}) رسیده است. '
            'برای افزایش سقف، پلن خود را ارتقا دهید.'
        )


# --------------------------------------------------------------------------- #
# Checkout
# --------------------------------------------------------------------------- #
def _callback_url() -> str:
    from django.conf import settings

    if settings.ZARRINPAL_CALLBACK_URL:
        return settings.ZARRINPAL_CALLBACK_URL
    scheme = 'https' if not settings.DEBUG else 'http'
    host = settings.BASE_DOMAIN if not settings.DEBUG else f'{settings.BASE_DOMAIN}:8000'
    return f'{scheme}://{host}/billing/callback/'


@transaction.atomic
def start_checkout(*, store, plan: SubscriptionPlan, user=None):
    """Create invoice + payment attempt and return (attempt, start_url)."""
    if plan.is_trial:
        raise CheckoutError('پلن آزمایشی نیازی به پرداخت ندارد.')
    if not plan.is_active:
        raise CheckoutError('این پلن در حال حاضر فعال نیست.')

    invoice = SubscriptionInvoice.objects.create(
        store=store, plan=plan, amount=plan.price, status=SubscriptionInvoice.Status.PENDING,
    )
    attempt = PaymentAttempt.objects.create(
        store=store,
        invoice=invoice,
        amount=plan.price,
        description=f'اشتراک {brand_name()} «{plan.name}» — {store.name}',
        status=PaymentAttempt.Status.PENDING,
    )

    client = ZarinPalClient()
    try:
        result = client.request_payment(
            amount=int(plan.price),
            callback_url=_callback_url(),
            description=attempt.description,
            mobile=user.phone if user else '',
            order_id=str(invoice.pk),
        )
    except GatewayError as exc:
        attempt.status = PaymentAttempt.Status.FAILED
        attempt.gateway_response = {'error': str(exc), 'code': exc.code, **exc.payload}
        attempt.save(update_fields=['status', 'gateway_response', 'updated_at'])
        invoice.status = SubscriptionInvoice.Status.FAILED
        invoice.save(update_fields=['status'])
        raise CheckoutError(str(exc)) from exc

    attempt.authority = result['authority']
    attempt.status = PaymentAttempt.Status.STARTED
    attempt.started_at = timezone.now()
    attempt.gateway_response = {'request': result}
    attempt.save(update_fields=['authority', 'status', 'started_at', 'gateway_response', 'updated_at'])
    return attempt, client.start_url(result['authority'])


# --------------------------------------------------------------------------- #
# Verify (idempotent — safe against duplicate callbacks / retries)
# --------------------------------------------------------------------------- #
@transaction.atomic
def verify_and_activate(authority: str, status_param: str = 'OK') -> dict:
    """Verify the callback with ZarinPal and activate the subscription.

    Returns ``{'ok': bool, 'unknown': bool, 'message': str, 'ref_id': ...}``.
    The row lock prevents two concurrent callbacks from applying twice.
    """
    if not authority:
        return {'ok': False, 'message': 'شناسه تراکنش ارسال نشده است.'}

    attempt = (
        PaymentAttempt.objects.select_for_update()
        .filter(authority=authority)
        .select_related('invoice', 'invoice__plan', 'store')
        .first()
    )
    if attempt is None:
        logger.warning('Callback for unknown authority=%s', authority)
        return {'ok': False, 'message': 'تراکنش پیدا نشد.'}

    invoice = attempt.invoice

    # --- idempotency: already applied ------------------------------------- #
    if attempt.status == PaymentAttempt.Status.SUCCESS:
        return {
            'ok': True, 'already': True, 'ref_id': attempt.ref_id,
            'message': 'پرداخت قبلاً با موفقیت ثبت شده است.',
            'subscription': get_current_subscription(attempt.store),
        }

    # --- user cancelled / gateway reported failure ------------------------- #
    if (status_param or '').upper() != 'OK':
        attempt.status = PaymentAttempt.Status.FAILED
        attempt.gateway_response = {**attempt.gateway_response, 'callback_status': status_param}
        attempt.verified_at = timezone.now()
        attempt.save(update_fields=['status', 'gateway_response', 'verified_at', 'updated_at'])
        if invoice.status == SubscriptionInvoice.Status.PENDING:
            invoice.status = SubscriptionInvoice.Status.FAILED
            invoice.save(update_fields=['status'])
        return {'ok': False, 'message': 'پرداخت ناموفق بود یا توسط شما لغو شد.'}

    # --- verify server-side (PRD: callback alone is never proof) ----------- #
    client = ZarinPalClient()
    try:
        # NOTE: the row lock is held across this short HTTP call on purpose —
        # it serialises duplicate callbacks of the same authority.
        result = client.verify(amount=int(attempt.amount), authority=authority)
    except GatewayError as exc:
        attempt.status = PaymentAttempt.Status.UNKNOWN
        attempt.gateway_response = {**attempt.gateway_response, 'verify_error': str(exc)}
        attempt.save(update_fields=['status', 'gateway_response', 'updated_at'])
        # Invoice stays pending — a Celery retry task (phase 2) will re-verify.
        return {
            'ok': False, 'unknown': True,
            'message': 'پرداخت شما در حال بررسی است؛ نتیجه به‌زودی اعلام می‌شود.',
        }

    if not result['ok']:
        attempt.status = PaymentAttempt.Status.FAILED
        attempt.gateway_response = {**attempt.gateway_response, 'verify': result['raw']}
        attempt.verified_at = timezone.now()
        attempt.save(update_fields=['status', 'gateway_response', 'verified_at', 'updated_at'])
        if invoice.status == SubscriptionInvoice.Status.PENDING:
            invoice.status = SubscriptionInvoice.Status.FAILED
            invoice.save(update_fields=['status'])
        return {
            'ok': False,
            'message': f'تأیید پرداخت ناموفق بود ({result.get("message") or result.get("code")}).',
        }

    # --- success: apply exactly once -------------------------------------- #
    attempt.status = PaymentAttempt.Status.SUCCESS
    attempt.ref_id = str(result.get('ref_id') or '')
    attempt.verified_at = timezone.now()
    attempt.gateway_response = {**attempt.gateway_response, 'verify': result['raw']}
    attempt.save(update_fields=['status', 'ref_id', 'verified_at', 'gateway_response', 'updated_at'])

    invoice.status = SubscriptionInvoice.Status.PAID
    invoice.paid_at = timezone.now()
    invoice.ref_id = attempt.ref_id

    subscription = _activate_subscription(
        store=attempt.store, plan=invoice.plan, invoice=invoice
    )
    invoice.subscription = subscription
    invoice.save(update_fields=['status', 'paid_at', 'ref_id', 'subscription'])

    log_action(
        action='subscription.paid',
        store=attempt.store,
        object_type='SubscriptionInvoice',
        object_id=invoice.pk,
        data={'ref_id': attempt.ref_id, 'amount': str(invoice.amount), 'plan': invoice.plan.slug},
    )
    return {
        'ok': True, 'ref_id': attempt.ref_id, 'invoice': invoice,
        'subscription': subscription,
        'message': 'پرداخت با موفقیت انجام شد.',
    }


def _activate_subscription(*, store, plan, invoice):
    """Extend the current subscription or start a new one."""
    now = timezone.now()
    current = get_current_subscription(store)
    base = now
    if current is not None and current.is_current:
        base = max(now, current.expires_at)
        current.auto_renew = False
        current.save(update_fields=['auto_renew'])
    subscription = Subscription.objects.create(
        store=store,
        plan=plan,
        status=Subscription.Status.ACTIVE,
        started_at=now,
        expires_at=base + timedelta(days=plan.duration_days),
        sms_quota_granted=int(plan.limit_map.get('sms_quota') or 0),
    )
    return subscription
