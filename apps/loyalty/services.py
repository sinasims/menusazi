"""Loyalty business rules: points ledger, tiers and campaign targeting (PRD 19).

All money amounts are Toman. One point is earned per 1,000 Toman of an order
by default. Every balance change creates a :class:`LoyaltyEntry`, and the
campaign sender only records sent counts — no bulk SMS is dispatched here.
"""
from datetime import timedelta
from decimal import Decimal
import secrets

from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q, Sum
from django.utils import timezone

from apps.audit.services import log_action
from apps.orders.models import Order

from .models import Campaign, CustomerProfile, LoyaltyEntry

TIER_BRONZE = CustomerProfile.Tier.BRONZE
TIER_SILVER = CustomerProfile.Tier.SILVER
TIER_GOLD = CustomerProfile.Tier.GOLD
TIER_PLATINUM = CustomerProfile.Tier.PLATINUM

# Redemption is worth 10% of the earn rate: 1 point per 1,000 Toman earned,
# 100 Toman off per point spent. A single code is always one-shot.
POINT_VALUE_TOMAN = 100
MAX_REDEEM_POINTS = 5000

# Current balance thresholds. Every comparison is "strictly below".
TIER_THRESHOLDS = (
    (1000, TIER_BRONZE),
    (3000, TIER_SILVER),
    (8000, TIER_GOLD),
)

# Count an order towards stats once it has been paid or reached the kitchen.
ACTIVE_ORDER_STATUSES = (
    Order.Status.ACCEPTED,
    Order.Status.PREPARING,
    Order.Status.READY,
    Order.Status.COMPLETED,
)
CLOSED_ORDER_STATUSES = (
    Order.Status.REJECTED,
    Order.Status.CANCELLED,
    Order.Status.REFUNDED,
)


class LoyaltyError(Exception):
    """User-facing loyalty error with a safe Persian message."""


def tier_for(points) -> str:
    """Map a points balance to a customer tier value."""
    try:
        value = int(points or 0)
    except (TypeError, ValueError):
        value = 0
    value = max(0, value)
    for threshold, tier in TIER_THRESHOLDS:
        if value < threshold:
            return tier
    return TIER_PLATINUM


def profile_for(store, phone, name='', create=True) -> CustomerProfile:
    """Resolve a customer profile by phone inside ``store``.

    Repeated orders with a slightly different customer name keep the original
    profile; a blank stored name is filled from the latest order if possible.
    """
    phone = (phone or '').strip()
    if len(phone) < 8:
        raise LoyaltyError('شماره موبایل معتبر وارد کنید.')
    name = (name or '').strip()[:120]

    profile = CustomerProfile.objects.filter(store=store, phone=phone).first()
    if profile is not None:
        if name and not profile.name:
            profile.name = name
            profile.save(update_fields=['name'])
        return profile

    if not create:
        raise LoyaltyError('مشتریای با این شماره موبایل یافت نشد.')

    try:
        return CustomerProfile.objects.create(store=store, phone=phone, name=name)
    except IntegrityError:
        # Concurrent first orders for the same phone — the winner already won.
        return CustomerProfile.objects.get(store=store, phone=phone)


def recompute_profile(profile: CustomerProfile) -> CustomerProfile:
    """Refresh order count, lifetime spend and last order date from orders."""
    orders = Order.objects.filter(store=profile.store, phone=profile.phone).filter(
        Q(payment_status=Order.PaymentStatus.PAID)
        | Q(status__in=ACTIVE_ORDER_STATUSES)
    ).exclude(status__in=CLOSED_ORDER_STATUSES)

    stats = orders.aggregate(
        orders_count=Count('pk'),
        total_spent=Sum('total_amount'),
        last_order_at=Max('created_at'),
    )
    profile.orders_count = stats['orders_count'] or 0
    profile.total_spent = stats['total_spent'] or Decimal('0')
    profile.last_order_at = stats['last_order_at']
    profile.save(update_fields=['orders_count', 'total_spent', 'last_order_at'])
    return profile


def earn_for_order(order: Order, rate=1) -> int:
    """Award points for an order at most once. Return newly earned points.

    ``rate`` multiplies the default of 1 point per 1,000 Toman. Calling this
    again for the same order always returns 0 — the order FK on the earn
    ledger entry is the idempotency key.
    """
    try:
        rate = int(rate)
    except (TypeError, ValueError):
        raise LoyaltyError('نرخ امتیاز نامعتبر است.')
    if rate <= 0:
        raise LoyaltyError('نرخ امتیاز باید بزرگتر از صفر باشد.')

    with transaction.atomic():
        fresh_order = Order.objects.select_for_update().get(pk=order.pk)
        already = LoyaltyEntry.objects.filter(
            order=fresh_order, kind=LoyaltyEntry.Kind.EARN,
        ).exists()
        if already:
            return 0

        total = int(fresh_order.total_amount or 0)
        points = max(0, total) // 1000 * rate
        profile = profile_for(
            fresh_order.store, fresh_order.phone, fresh_order.customer_name,
        )
        profile = CustomerProfile.objects.select_for_update().get(pk=profile.pk)

        LoyaltyEntry.objects.create(
            profile=profile,
            order=fresh_order,
            kind=LoyaltyEntry.Kind.EARN,
            points=points,
            note=f'امتیاز سفارش {fresh_order.display_number}',
        )
        profile.points += points
        profile.tier = tier_for(profile.points)
        recompute_profile(profile)
        profile.save(update_fields=['points', 'tier'])
        log_action(
            action='loyalty.points_earned', store=fresh_order.store,
            object_type='CustomerProfile', object_id=profile.pk,
            data={'order': fresh_order.order_no, 'points': points},
        )
        return points


def revoke_order_points(order: Order) -> int:
    """Take back the points ``order`` earned when it is rejected or refunded.

    Returns the number of points revoked (0 when the order never earned any,
    or when the points were already taken back). Idempotent through the
    unique ``(order, kind)`` ledger row, exactly like :func:`earn_for_order`.
    The balance is clamped at zero — ``points`` is a positive field, so a
    customer who already spent the points cannot be pushed into a deficit;
    the ledger then records only what was actually left to take back.
    """
    with transaction.atomic():
        fresh_order = Order.objects.select_for_update().get(pk=order.pk)
        earn = LoyaltyEntry.objects.filter(
            order=fresh_order, kind=LoyaltyEntry.Kind.EARN,
        ).first()
        if earn is None:
            return 0
        if LoyaltyEntry.objects.filter(
            order=fresh_order, kind=LoyaltyEntry.Kind.REVOKE,
        ).exists():
            return 0

        profile = CustomerProfile.objects.select_for_update().get(pk=earn.profile_id)
        revoke = min(earn.points, profile.points)
        LoyaltyEntry.objects.create(
            profile=profile,
            order=fresh_order,
            kind=LoyaltyEntry.Kind.REVOKE,
            points=-revoke,
            note=f'بازگردان امتیاز سفارش {fresh_order.display_number}',
        )
        profile.points -= revoke
        profile.tier = tier_for(profile.points)
        recompute_profile(profile)
        profile.save(update_fields=['points', 'tier'])
        log_action(
            action='loyalty.points_revoked', store=fresh_order.store,
            object_type='CustomerProfile', object_id=profile.pk,
            data={'order': fresh_order.order_no, 'points': -revoke},
        )
        return revoke


def spend_points(profile: CustomerProfile, points, order=None) -> LoyaltyEntry:
    """Atomically debit points and return the negative ledger entry."""
    try:
        points = int(points)
    except (TypeError, ValueError):
        raise LoyaltyError('مقدار امتیاز نامعتبر است.')
    if points <= 0:
        raise LoyaltyError('مقدار امتیاز باید بزرگتر از صفر باشد.')
    if order is not None and order.store_id != profile.store_id:
        raise LoyaltyError('سفارش انتخابشده به این فروشگاه تعلق ندارد.')

    with transaction.atomic():
        fresh = CustomerProfile.objects.select_for_update().get(pk=profile.pk)
        if fresh.points < points:
            raise LoyaltyError('امتیاز کافی برای این استفاده وجود ندارد.')

        entry = LoyaltyEntry.objects.create(
            profile=fresh,
            order=order,
            kind=LoyaltyEntry.Kind.SPEND,
            points=-points,
            note='استفاده از امتیاز وفاداری',
        )
        fresh.points -= points
        fresh.tier = tier_for(fresh.points)
        fresh.save(update_fields=['points', 'tier'])
        profile.points = fresh.points
        profile.tier = fresh.tier
        log_action(
            action='loyalty.points_spent', store=fresh.store,
            object_type='CustomerProfile', object_id=fresh.pk,
            data={'points': -points, 'entry': entry.pk},
        )
        return entry


def adjust_points(profile: CustomerProfile, points, note='', user=None) -> LoyaltyEntry:
    """Apply a signed manual correction and audit it."""
    try:
        points = int(points)
    except (TypeError, ValueError):
        raise LoyaltyError('مقدار امتیاز نامعتبر است.')
    if points == 0:
        raise LoyaltyError('مقدار تغییر امتیاز نمیتواند صفر باشد.')

    with transaction.atomic():
        fresh = CustomerProfile.objects.select_for_update().get(pk=profile.pk)
        if fresh.points + points < 0:
            raise LoyaltyError('امتیاز نهایی نمیتواند منفی باشد.')

        entry = LoyaltyEntry.objects.create(
            profile=fresh,
            kind=LoyaltyEntry.Kind.ADJUST,
            points=points,
            note=(note or '').strip()[:1000],
        )
        fresh.points += points
        fresh.tier = tier_for(fresh.points)
        fresh.save(update_fields=['points', 'tier'])
        profile.points = fresh.points
        profile.tier = fresh.tier
        log_action(
            action='loyalty.points_adjusted', store=fresh.store, actor=user,
            object_type='CustomerProfile', object_id=fresh.pk,
            data={'points': points, 'note': entry.note, 'entry': entry.pk},
        )
        return entry


@transaction.atomic
def redeem_points_for_phone(store, phone, points):
    """Convert verified customer points into a one-shot discount coupon.

    Phone ownership must be verified by OTP *before* calling this function.
    The ledger debit and the coupon creation share one transaction, so a
    failure can never leave points spent without a usable code.
    """
    from apps.discounts.models import Coupon

    try:
        points = int(points)
    except (TypeError, ValueError):
        raise LoyaltyError('مقدار امتیاز نامعتبر است.')
    if points <= 0:
        raise LoyaltyError('مقدار امتیاز باید بزرگتر از صفر باشد.')
    if points > MAX_REDEEM_POINTS:
        raise LoyaltyError(
            f'حداکثر {MAX_REDEEM_POINTS:,} امتیاز در هر بار قابل استفاده است.'
        )

    profile = profile_for(store, phone, create=False)
    if profile is None:
        raise LoyaltyError('برای این شماره حساب وفاداری وجود ندارد.')
    if points > profile.points:
        raise LoyaltyError('امتیاز کافی برای این استفاده وجود ندارد.')

    spend_points(profile, points)
    amount = points * POINT_VALUE_TOMAN
    for _ in range(5):
        code = f'LOY-{secrets.token_hex(4).upper()}'
        if not Coupon.objects.filter(store=store, code=code).exists():
            break
    else:
        raise LoyaltyError('کد تخفیف ایجاد نشد؛ لطفاً دوباره تلاش کنید.')

    Coupon.objects.create(
        store=store, code=code, kind=Coupon.Kind.AMOUNT, value=amount,
        min_order=0, usage_limit=1, per_customer_limit=1, is_active=True,
    )
    log_action(
        action='loyalty.points_redeemed', store=store,
        object_type='CustomerProfile', object_id=profile.pk,
        data={'points': points, 'amount': amount, 'code': code},
    )
    profile.refresh_from_db(fields=['points'])
    return {'code': code, 'amount': amount, 'points': points, 'balance': profile.points}


def campaign_recipients(campaign: Campaign):
    """Profiles eligible for ``campaign`` (opted in, inactive, within window)."""
    now = timezone.now()
    if campaign.status == Campaign.Status.CANCELLED:
        return CustomerProfile.objects.none()
    if campaign.starts_at and campaign.starts_at > now:
        return CustomerProfile.objects.none()
    if campaign.ends_at and campaign.ends_at < now:
        return CustomerProfile.objects.none()

    recipients = CustomerProfile.objects.filter(
        store=campaign.store, marketing_opt_in=True,
    )
    days = campaign.inactive_days
    if days is not None:
        threshold = now - timedelta(days=days)
        recipients = recipients.filter(
            Q(last_order_at__lte=threshold)
            | Q(last_order_at__isnull=True, joined_at__lte=threshold)
        )
    return recipients.order_by('last_order_at', 'joined_at')


def mark_campaign_sent(campaign: Campaign, count) -> Campaign:
    """Record a sent batch, capped by the campaign's SMS budget.

    This deliberately does not send SMS. It only guards and records usage so
    a later delivery worker can be wired in without double counting.
    """
    try:
        count = int(count)
    except (TypeError, ValueError):
        raise LoyaltyError('تعداد گیرندگان نامعتبر است.')
    if count < 0:
        raise LoyaltyError('تعداد گیرندگان نامعتبر است.')

    with transaction.atomic():
        fresh = Campaign.objects.select_for_update().get(pk=campaign.pk)
        if fresh.status == Campaign.Status.CANCELLED:
            raise LoyaltyError('کمپین لغو شده و قابل ارسال نیست.')
        if count > fresh.remaining_sms:
            raise LoyaltyError(
                f'سهمیه پیامک کافی نیست؛ {fresh.remaining_sms} پیامک باقی مانده است.'
            )
        if count:
            fresh.sent_count += count
            fresh.status = Campaign.Status.SENT
            fresh.save(update_fields=['sent_count', 'status', 'updated_at'])
            log_action(
                action='loyalty.campaign_marked_sent', store=fresh.store,
                object_type='Campaign', object_id=fresh.pk,
                data={'count': count, 'sent_count': fresh.sent_count},
            )
        campaign.sent_count = fresh.sent_count
        campaign.status = fresh.status
        return fresh
