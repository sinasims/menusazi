"""Platform super-admin panel (``/manage/``) — staff only."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import user_passes_test

superuser_required = user_passes_test(lambda u: u.is_active and u.is_superuser)
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.blog.forms import BlogPostForm
from apps.blog.models import BlogPost
from apps.subscriptions.models import (
    PaymentAttempt,
    Subscription,
    SubscriptionInvoice,
    SubscriptionPlan,
)
from apps.tenants.models import Store, StoreDomain

from .forms import PlanForm


@staff_member_required
def overview(request):
    month_start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    revenue = (
        SubscriptionInvoice.objects.filter(
            status=SubscriptionInvoice.Status.PAID, paid_at__gte=month_start
        ).aggregate(total=Sum('amount'))['total'] or 0
    )
    monthly_revenue = (
        SubscriptionInvoice.objects.filter(status=SubscriptionInvoice.Status.PAID)
        .annotate(month=TruncMonth('paid_at'))
        .values('month')
        .annotate(total=Sum('amount'), count=Count('id'))
        .order_by('-month')[:12]
    )
    max_revenue = max(
        [int(r['total'] or 0) for r in monthly_revenue] or [0],
    )
    context = {
        'stats': {
            'stores': Store.objects.count(),
            'active_stores': Store.objects.filter(status=Store.Status.ACTIVE).count(),
            'active_subs': Subscription.objects.filter(
                status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIAL],
                expires_at__gt=timezone.now(),
            ).count(),
            'revenue_month': revenue,
            'unknown_payments': PaymentAttempt.objects.filter(
                status=PaymentAttempt.Status.UNKNOWN
            ).count(),
            'pending_domains': StoreDomain.objects.filter(verified_at__isnull=True).count(),
        },
        'monthly_revenue': monthly_revenue,
        'max_revenue': max_revenue or 1,
        'recent_stores': Store.objects.order_by('-created_at')[:8],
        'recent_audit': AuditLog.objects.select_related('store', 'actor')[:15],
        'section': 'overview',
    }
    return render(request, 'platform/overview.html', context)


# --------------------------------------------------------------------------- #
# Stores
# --------------------------------------------------------------------------- #
@staff_member_required
def store_list(request):
    qs = Store.objects.all().order_by('-created_at')
    query = (request.GET.get('q') or '').strip()
    if query:
        qs = qs.filter(name__icontains=query) | qs.filter(slug__icontains=query)
    status_filter = request.GET.get('status')
    if status_filter:
        qs = qs.filter(status=status_filter)
    stores = qs.distinct()[:200]
    return render(
        request,
        'platform/stores.html',
        {'stores': stores, 'query': query, 'status_filter': status_filter, 'section': 'stores'},
    )


@staff_member_required
def store_detail(request, store_id):
    store = get_object_or_404(Store, pk=store_id)
    context = {
        'store': store,
        'memberships': store.memberships.select_related('user'),
        'subscriptions': store.subscriptions.select_related('plan'),
        'invoices': store.invoices.select_related('plan')[:20],
        'domains': store.domains.all(),
        'audit': store.audit_logs.all()[:20],
        'section': 'stores',
    }
    return render(request, 'platform/store_detail.html', context)


@staff_member_required
@require_POST
def store_action(request, store_id):
    store = get_object_or_404(Store, pk=store_id)
    action = request.POST.get('action')
    if action == 'suspend':
        store.status = Store.Status.SUSPENDED
        message = 'فروشگاه معلق شد.'
    elif action == 'activate':
        store.status = Store.Status.ACTIVE
        message = 'فروشگاه فعال شد.'
    elif action == 'feature_on':
        store.is_featured = True
        message = 'فروشگاه در لندینگ نمایش داده می‌شود.'
    elif action == 'feature_off':
        store.is_featured = False
        message = 'نمایش در لندینگ برداشته شد.'
    else:
        messages.error(request, 'عملیات نامعتبر است.')
        return redirect('platform_store_detail', store_id=store.pk)
    store.save(update_fields=['status', 'is_featured', 'updated_at'])
    log_action(
        action=f'platform.store.{action}', request=request, store=store,
        object_type='Store', object_id=store.pk,
    )
    messages.success(request, message)
    return redirect('platform_store_detail', store_id=store.pk)


# --------------------------------------------------------------------------- #
# Plans
# --------------------------------------------------------------------------- #
@staff_member_required
def plan_list(request):
    plans = SubscriptionPlan.objects.annotate(
        subs=Count('subscriptions'),
        paid_invoices=Count(
            'invoices', filter=Q(invoices__status=SubscriptionInvoice.Status.PAID)
        ),
    )
    return render(
        request, 'platform/plans.html', {'plans': plans, 'section': 'plans'},
    )


@staff_member_required
def plan_edit(request, plan_id=None):
    plan = None
    if plan_id:
        plan = get_object_or_404(SubscriptionPlan, pk=plan_id)
    if request.method == 'POST':
        form = PlanForm(request.POST, instance=plan)
        if form.is_valid():
            saved = form.save()
            log_action(
                action='platform.plan.created' if plan is None else 'platform.plan.updated',
                request=request, object_type='SubscriptionPlan', object_id=saved.pk,
                data={'slug': saved.slug},
            )
            messages.success(request, 'پلن ذخیره شد.')
            return redirect('platform_plans')
    else:
        form = PlanForm(instance=plan)
    return render(
        request,
        'platform/plan_form.html',
        {'form': form, 'plan': plan, 'section': 'plans'},
    )


# --------------------------------------------------------------------------- #
# Domains & payments
# --------------------------------------------------------------------------- #
@staff_member_required
def domain_list(request):
    domains = StoreDomain.objects.select_related('store').order_by('-created_at')
    return render(
        request,
        'platform/domains.html',
        {'domains': domains, 'section': 'domains'},
    )


@staff_member_required
@require_POST
def domain_verify_manual(request, domain_id):
    domain = get_object_or_404(StoreDomain, pk=domain_id)
    from django.utils import timezone as tz

    if domain.verified_at is None:
        domain.verified_at = tz.now()
        domain.save(update_fields=['verified_at'])
        log_action(
            action='platform.domain.verified', request=request, store=domain.store,
            object_type='StoreDomain', object_id=domain.domain,
        )
        messages.success(request, f'دامنه «{domain.domain}» تأیید شد.')
    else:
        messages.info(request, 'این دامنه قبلاً تأیید شده است.')
    return redirect('platform_domains')


@staff_member_required
def transaction_list(request):
    attempts = PaymentAttempt.objects.select_related('store', 'invoice').order_by('-created_at')
    status_filter = request.GET.get('status')
    if status_filter:
        attempts = attempts.filter(status=status_filter)
    attempts = attempts[:200]
    return render(
        request,
        'platform/transactions.html',
        {'attempts': attempts, 'status_filter': status_filter, 'section': 'transactions'},
    )


# --------------------------------------------------------------------------- #
# Blog (super-user writes, landing + /blog/ publish)
# --------------------------------------------------------------------------- #
@superuser_required
def blog_list(request):
    posts = BlogPost.objects.all()  # Meta ordering: newest first
    return render(
        request, 'platform/blog_list.html', {'posts': posts, 'section': 'blog'},
    )


@superuser_required
def blog_edit(request, post_id=None):
    post = None
    if post_id:
        post = get_object_or_404(BlogPost, pk=post_id)
    if request.method == 'POST':
        form = BlogPostForm(request.POST, request.FILES, instance=post)
        if form.is_valid():
            saved = form.save()
            log_action(
                action='platform.blog.created' if post is None else 'platform.blog.updated',
                request=request, object_type='BlogPost', object_id=saved.pk,
                data={'slug': saved.slug, 'is_published': saved.is_published},
            )
            messages.success(request, 'پست وبلاگ ذخیره شد.')
            return redirect('platform_blog_list')
    else:
        form = BlogPostForm(instance=post)
    return render(
        request,
        'platform/blog_form.html',
        {'form': form, 'post': post, 'section': 'blog'},
    )
