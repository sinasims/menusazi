"""Rolled-back integration checks for loyalty points and campaigns (PRD 19).

Creates a profile, earns twice on the same order (second call must be a
no-op), spends and adjusts points, then targets inactive opted-in customers
and records a campaign send. Every write lives inside one outer atomic block
that is rolled back at the end — no test data is left behind.
"""
import os
import sys
import uuid
from datetime import timedelta
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.loyalty.models import Campaign, CustomerProfile, LoyaltyEntry  # noqa: E402
from apps.loyalty.services import (  # noqa: E402
    LoyaltyError,
    adjust_points,
    campaign_recipients,
    earn_for_order,
    mark_campaign_sent,
    profile_for,
    recompute_profile,
    revoke_order_points,
    spend_points,
    tier_for,
)
from apps.orders.models import Order  # noqa: E402
from apps.orders.services import set_order_status  # noqa: E402
from apps.tenants.models import Store, StoreMembership  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    extra = f'  [{detail}]' if detail else ''
    print(f'{"OK " if ok else "FAIL"} {label:52}{extra}')


class Rollback(Exception):
    """Unwinds the outer atomic block after the checks."""


def main():
    with transaction.atomic():
        store = Store.objects.filter(status=Store.Status.ACTIVE, slug='cafe').first()
        if store is None:
            store = Store.objects.filter(status=Store.Status.ACTIVE).first()
        if store is None:
            raise SystemExit('no active store found — run seed_dev.py first')

        run = uuid.uuid4().hex[:10]
        phone = f'0999{run}'
        name = 'مشتری وفاداری تست'

        # ------------------------------------------------------------------ #
        # 1. Profile resolution.
        # ------------------------------------------------------------------ #
        profile = profile_for(store, phone, name=name)
        check('profile created', profile.pk is not None and profile.store_id == store.pk)
        same = profile_for(store, phone)
        check('same phone reuses profile', same.pk == profile.pk)
        try:
            profile_for(store, f'0888{run}', create=False)
        except LoyaltyError:
            check('create=False raises for unknown phone', True)
        else:
            check('create=False raises for unknown phone', False)

        # ------------------------------------------------------------------ #
        # 2. Order stats and idempotent earning.
        # ------------------------------------------------------------------ #
        total = Decimal('2500000')  # 2,500 points at 1 point / 1,000 Toman
        order = Order.objects.create(
            store=store,
            order_no=f'LOY{run.upper()}',
            idempotency_key=f'loyalty-test-{run}',
            order_type=Order.OrderType.PICKUP,
            customer_name=name,
            phone=phone,
            items_amount=total,
            total_amount=total,
            payment_method=Order.PaymentMethod.COUNTER,
            payment_status=Order.PaymentStatus.PAID,
            status=Order.Status.COMPLETED,
        )
        recompute_profile(profile)
        profile.refresh_from_db()
        check('recompute counted paid order', profile.orders_count == 1)
        check('recompute summed spend', int(profile.total_spent) == int(total))
        check('recompute set last order date', profile.last_order_at is not None)

        earned = earn_for_order(order)
        check('earned 1 point per 1000 toman', earned == 2500, f'earned={earned}')
        second = earn_for_order(order)
        check('second earn is idempotent', second == 0, f'second={second}')
        earn_count = LoyaltyEntry.objects.filter(
            profile=profile, order=order, kind=LoyaltyEntry.Kind.EARN,
        ).count()
        check('exactly one earn ledger row', earn_count == 1)

        profile.refresh_from_db()
        check('balance after earn', profile.points == 2500)
        check('tier after earn is silver', profile.tier == CustomerProfile.Tier.SILVER)
        check('tier boundaries', (
            tier_for(0) == CustomerProfile.Tier.BRONZE
            and tier_for(999) == CustomerProfile.Tier.BRONZE
            and tier_for(1000) == CustomerProfile.Tier.SILVER
            and tier_for(2999) == CustomerProfile.Tier.SILVER
            and tier_for(3000) == CustomerProfile.Tier.GOLD
            and tier_for(7999) == CustomerProfile.Tier.GOLD
            and tier_for(8000) == CustomerProfile.Tier.PLATINUM
        ))

        # ------------------------------------------------------------------ #
        # 3. Spend / manual adjustment with ledger and balance checks.
        # ------------------------------------------------------------------ #
        entry = spend_points(profile, 700, order=order)
        check('spend writes negative entry', entry.points == -700 and entry.kind == 'spend')
        profile.refresh_from_db()
        check('balance after spend', profile.points == 1800)
        check('tier after spend', profile.tier == CustomerProfile.Tier.SILVER)
        try:
            spend_points(profile, 999999)
        except LoyaltyError as exc:
            check('overspend rejected with Persian message', 'امتیاز' in str(exc), str(exc))
        else:
            check('overspend rejected with Persian message', False)

        adjust_points(profile, 6500, note='پاداش تستی', user=None)
        profile.refresh_from_db()
        check('manual adjustment updates balance', profile.points == 8300)
        # 8,300 points crosses the platinum threshold (>= 8,000).
        check('manual adjustment updates tier', profile.tier == CustomerProfile.Tier.PLATINUM)
        adjust_count = LoyaltyEntry.objects.filter(
            profile=profile, kind=LoyaltyEntry.Kind.ADJUST,
        ).count()
        check('adjustment written to ledger', adjust_count == 1)

        # ------------------------------------------------------------------ #
        # 4. Campaign targeting and budgeted send recording.
        # ------------------------------------------------------------------ #
        old = timezone.now() - timedelta(days=40)
        CustomerProfile.objects.filter(pk=profile.pk).update(last_order_at=old)

        recent = profile_for(store, f'0777{run}', name='مشتری اخیر')
        CustomerProfile.objects.filter(pk=recent.pk).update(last_order_at=timezone.now())

        opted_out = profile_for(store, f'0666{run}', name='بدون رضایت')
        CustomerProfile.objects.filter(pk=opted_out.pk).update(
            last_order_at=old, marketing_opt_in=False,
        )
        CustomerProfile.objects.filter(pk=profile.pk).update(marketing_opt_in=True)

        membership = store.memberships.filter(
            role=StoreMembership.Role.OWNER, status=StoreMembership.Status.ACTIVE,
        ).first()
        campaign = Campaign.objects.create(
            store=store,
            name=f'کمپین تست {run}',
            message='پیام تستی باشگاه مشتریان',
            coupon_code=f'BACK{run}',
            inactive_days=30,
            budget_sms=5,
            status=Campaign.Status.DRAFT,
            created_by=membership.user if membership else None,
        )
        recipient_ids = set(campaign_recipients(campaign).values_list('pk', flat=True))
        check('inactive opted-in customer targeted', profile.pk in recipient_ids)
        check('recent customer excluded', recent.pk not in recipient_ids)
        check('opted-out customer excluded', opted_out.pk not in recipient_ids)

        count = campaign_recipients(campaign).count()
        mark_campaign_sent(campaign, count)
        campaign.refresh_from_db()
        check('sent count recorded', campaign.sent_count == count, f'count={count}')
        check('campaign marked sent', campaign.status == Campaign.Status.SENT)
        try:
            mark_campaign_sent(campaign, campaign.remaining_sms + 1)
        except LoyaltyError as exc:
            check('sms budget enforced', 'سهمیه' in str(exc), str(exc))
        else:
            check('sms budget enforced', False)
        campaign.refresh_from_db()
        check('budget not exceeded', campaign.sent_count == count)

        # ------------------------------------------------------------------ #
        # 5. Revocation on refund/reject — clawback, idempotency, clamp.
        # ------------------------------------------------------------------ #
        profile.refresh_from_db()
        before = profile.points

        claw_order = Order.objects.create(
            store=store,
            order_no=f'LOVRC{run.upper()}',
            idempotency_key=f'loyalty-claw-{run}',
            order_type=Order.OrderType.PICKUP,
            customer_name=name,
            phone=phone,
            items_amount=Decimal('45000'),
            total_amount=Decimal('45000'),
            payment_method=Order.PaymentMethod.COUNTER,
            payment_status=Order.PaymentStatus.PAID,
            status=Order.Status.READY,
        )
        set_order_status(claw_order, Order.Status.COMPLETED, note='تست تحویل')
        profile.refresh_from_db()
        check('completion hook earns points', profile.points == before + 45,
              f'points={profile.points}')

        set_order_status(claw_order, Order.Status.REFUNDED, note='تست بازپرداخت')
        profile.refresh_from_db()
        check('refund hook revokes the points', profile.points == before,
              f'points={profile.points}')
        claw_count = LoyaltyEntry.objects.filter(
            profile=profile, order=claw_order, kind=LoyaltyEntry.Kind.REVOKE,
        ).count()
        check('revoke written to ledger', claw_count == 1)
        check('second revoke is idempotent', revoke_order_points(claw_order) == 0)

        never = Order.objects.create(
            store=store,
            order_no=f'LOVNE{run.upper()}',
            idempotency_key=f'loyalty-never-{run}',
            order_type=Order.OrderType.PICKUP,
            customer_name=name,
            phone=phone,
            items_amount=Decimal('50000'),
            total_amount=Decimal('50000'),
            payment_method=Order.PaymentMethod.COUNTER,
            payment_status=Order.PaymentStatus.UNPAID,
            status=Order.Status.REJECTED,
        )
        check('revoke of a never-earned order is a no-op',
              revoke_order_points(never) == 0)

        # Balance clamp: points the customer already spent are not clawed
        # back below zero — the ledger records only what was actually left.
        clamp_order = Order.objects.create(
            store=store,
            order_no=f'LOVCL{run.upper()}',
            idempotency_key=f'loyalty-clamp-{run}',
            order_type=Order.OrderType.PICKUP,
            customer_name=name,
            phone=phone,
            items_amount=Decimal('45000'),
            total_amount=Decimal('45000'),
            payment_method=Order.PaymentMethod.COUNTER,
            payment_status=Order.PaymentStatus.PAID,
            status=Order.Status.READY,
        )
        set_order_status(clamp_order, Order.Status.COMPLETED, note='تست تحویل')
        profile.refresh_from_db()
        spend_points(profile, profile.points - 10)  # leave only 10 points
        set_order_status(clamp_order, Order.Status.REFUNDED, note='تست بازپرداخت')
        profile.refresh_from_db()
        check('clawback clamps at the available balance', profile.points == 0,
              f'points={profile.points}')
        clamp_entry = LoyaltyEntry.objects.filter(
            order=clamp_order, kind=LoyaltyEntry.Kind.REVOKE,
        ).first()
        check('clamped revoke records only what was left',
              clamp_entry is not None and clamp_entry.points == -10,
              f'entry={clamp_entry.points if clamp_entry else None}')
        check('tier recomputed down after clamp',
              profile.tier == CustomerProfile.Tier.BRONZE, f'tier={profile.tier}')

        raise Rollback()


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
