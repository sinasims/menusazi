"""Billing pages: overview, checkout start, gateway callback, receipts."""
from django.conf import settings
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.core.branding import apply_brand, get_site_settings
from apps.dashboard.decorators import owner_required, store_panel_required

from .models import SubscriptionInvoice, SubscriptionPlan
from .models import PaymentAttempt
from .services import (
    CheckoutError,
    get_current_subscription,
    start_checkout,
    verify_and_activate,
)


@owner_required
def billing_overview(request):
    store = request.panel_store
    # Legacy seeded copy may still carry the original product name.
    site = get_site_settings(request)
    plans = [
        plan for plan in SubscriptionPlan.objects.filter(is_active=True)
    ]
    for plan in plans:
        plan.features = [apply_brand(feature, site) for feature in (plan.features or [])]
        plan.description = apply_brand(plan.description, site)
    context = {
        'panel_section': 'billing',
        'subscription': get_current_subscription(store),
        'plans': plans,
        'invoices': store.invoices.select_related('plan')[:20],
        'attempts': store.payment_attempts.select_related('invoice')[:20],
        'zp_mode': settings.ZARRINPAL_MODE,
        'merchant_configured': bool(settings.ZARRINPAL_MERCHANT_ID),
    }
    context['selected_plan_slug'] = request.GET.get('plan') or ''
    return render(request, 'dashboard/billing.html', context)


@owner_required
@require_POST
def billing_start(request):
    store = request.panel_store
    plan = get_object_or_404(SubscriptionPlan, pk=request.POST.get('plan_id'), is_active=True)
    try:
        _attempt, start_url = start_checkout(store=store, plan=plan, user=request.user)
    except CheckoutError as exc:
        messages.error(request, str(exc))
        return redirect('billing_overview')
    return redirect(start_url)


@require_GET
def billing_callback(request):
    """Gateway return URL — the authoritative check is the server-side verify."""
    authority = request.GET.get('Authority') or request.GET.get('authority')
    status_param = request.GET.get('Status') or request.GET.get('status') or ''
    result = verify_and_activate(authority, status_param)
    context = {
        'result': result,
        'subscription': result.get('subscription'),
        'ref_id': result.get('ref_id', ''),
    }
    return render(request, 'billing/callback.html', context)


@store_panel_required
def billing_receipt(request, invoice_id):
    invoice = get_object_or_404(
        SubscriptionInvoice.objects.select_related('plan'),
        pk=invoice_id,
        store=request.panel_store,
    )
    attempts = invoice.attempts.all()
    return render(
        request,
        'dashboard/invoice_detail.html',
        {'invoice': invoice, 'attempts': attempts, 'panel_section': 'billing'},
    )


def select_plan(request, plan_slug):
    """Landing-page plan CTA → login/register when needed → billing with that plan.

    Keeping this as a single entry point means anonymous visitors, new owners and
    existing owners all end up on the same billing page with the chosen plan
    highlighted, without changing the OTP flow or the registration wizard logic.
    """
    plan = get_object_or_404(SubscriptionPlan, slug=plan_slug, is_active=True)
    billing_url = f'/billing/?plan={plan.slug}'
    resume_url = f'/billing/select/{plan.slug}/'

    if not request.user.is_authenticated:
        return redirect(f'/auth/?next={resume_url}')
    if request.user.store_memberships.filter(role='owner', status='active').exists():
        return redirect(billing_url)
    if request.user.courier_profiles.filter(is_active=True).exists():
        return redirect('/courier/')
    if request.user.store_memberships.exists():
        return redirect('/dashboard/')
    return redirect(f'/register/?next={resume_url}')


@owner_required
@require_POST
def billing_recheck(request, attempt_id):
    """Re-verify a saved authority when the gateway callback never arrived."""
    attempt = get_object_or_404(
        PaymentAttempt, pk=attempt_id, store=request.panel_store,
    )
    if not attempt.authority:
        messages.error(request, 'شناسه تراکنش برای این تلاش پرداخت ثبت نشده است.')
        return redirect('billing_overview')
    result = verify_and_activate(attempt.authority, 'OK')
    if result.get('ok'):
        messages.success(request, result.get('message') or 'پرداخت تأیید و اشتراک فعال شد.')
    else:
        messages.error(request, result.get('message') or 'پرداخت تأیید نشد.')
    return redirect('billing_overview')
