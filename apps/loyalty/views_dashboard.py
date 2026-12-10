"""Store-panel views for customers, points ledger and campaigns (PRD 19)."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.dashboard.decorators import role_required, store_panel_required

from .forms import CampaignForm, PointAdjustmentForm
from .models import Campaign, CustomerProfile, LoyaltyEntry
from .services import (
    LoyaltyError,
    adjust_points,
    campaign_recipients,
    mark_campaign_sent,
)


@store_panel_required
@role_required('owner', 'manager', 'staff')
def customer_list(request):
    store = request.panel_store
    query = (request.GET.get('q') or '').strip()
    tier = request.GET.get('tier', '')

    profiles = store.loyalty_profiles.all()
    if query:
        profiles = profiles.filter(name__icontains=query) | profiles.filter(phone__icontains=query)
    if tier in CustomerProfile.Tier.values:
        profiles = profiles.filter(tier=tier)

    return render(request, 'dashboard/loyalty_customers.html', {
        'profiles': profiles[:100],
        'query': query,
        'tier_filter': tier,
        'tier_choices': CustomerProfile.Tier.choices,
        'panel_section': 'loyalty',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def customer_detail(request, profile_id):
    store = request.panel_store
    profile = get_object_or_404(CustomerProfile, pk=profile_id, store=store)
    entries = profile.entries.select_related('order')
    return render(request, 'dashboard/loyalty_customer_detail.html', {
        'profile': profile,
        'entries': entries[:100],
        'entry_kinds': LoyaltyEntry.Kind.choices,
        'form': PointAdjustmentForm(),
        'panel_section': 'loyalty',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
@require_POST
def loyalty_adjust(request, profile_id):
    store = request.panel_store
    profile = get_object_or_404(CustomerProfile, pk=profile_id, store=store)
    form = PointAdjustmentForm(request.POST)
    if form.is_valid():
        try:
            adjust_points(
                profile,
                form.cleaned_data['points'],
                note=form.cleaned_data['note'],
                user=request.user,
            )
        except LoyaltyError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'امتیاز مشتری تعدیل و در دفترکل ثبت شد.')
    else:
        messages.error(request, 'اطلاعات تعدیل امتیاز نامعتبر است.')
    return redirect('loyalty_customer_detail', profile_id=profile.pk)


@store_panel_required
@role_required('owner', 'manager', 'staff')
def campaign_list(request):
    store = request.panel_store
    campaigns = store.loyalty_campaigns.all()
    return render(request, 'dashboard/loyalty_campaigns.html', {
        'campaigns': campaigns[:100],
        'status_choices': Campaign.Status.choices,
        'panel_section': 'loyalty',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def campaign_create(request):
    store = request.panel_store
    if request.method == 'POST':
        form = CampaignForm(request.POST)
        if form.is_valid():
            campaign = form.save(commit=False)
            campaign.store = store
            campaign.created_by = request.user
            campaign.save()
            log_action(
                action='loyalty.campaign_created', request=request, store=store,
                object_type='Campaign', object_id=campaign.pk,
                data={'name': campaign.name},
            )
            messages.success(request, 'کمپین ایجاد شد.')
            return redirect('campaign_list')
    else:
        form = CampaignForm()

    return render(request, 'dashboard/loyalty_campaign_form.html', {
        'form': form,
        'campaign': None,
        'panel_section': 'loyalty',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def campaign_edit(request, campaign_id):
    store = request.panel_store
    campaign = get_object_or_404(Campaign, pk=campaign_id, store=store)
    if request.method == 'POST':
        form = CampaignForm(request.POST, instance=campaign)
        if form.is_valid():
            form.save()
            log_action(
                action='loyalty.campaign_updated', request=request, store=store,
                object_type='Campaign', object_id=campaign.pk,
                data={'name': campaign.name},
            )
            messages.success(request, 'کمپین بهروزرسانی شد.')
            return redirect('campaign_list')
    else:
        form = CampaignForm(instance=campaign)

    return render(request, 'dashboard/loyalty_campaign_form.html', {
        'form': form,
        'campaign': campaign,
        'panel_section': 'loyalty',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def campaign_preview(request, campaign_id):
    store = request.panel_store
    campaign = get_object_or_404(Campaign, pk=campaign_id, store=store)
    recipients = campaign_recipients(campaign)
    recipient_count = recipients.count()

    if request.method == 'POST':
        try:
            count = int(request.POST.get('count', recipient_count))
        except (TypeError, ValueError):
            count = -1
        try:
            mark_campaign_sent(campaign, count)
        except LoyaltyError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f'{count} ارسال کمپین ثبت شد (پیامکی ارسال نشد).')
            return redirect('campaign_list')

    return render(request, 'dashboard/loyalty_campaign_preview.html', {
        'campaign': campaign,
        'recipients': recipients[:100],
        'recipient_count': recipient_count,
        'panel_section': 'loyalty',
    })
