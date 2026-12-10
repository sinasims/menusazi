"""Store panel sections: staff, custom domains and store settings."""
import re
import secrets
from datetime import datetime

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from apps.dashboard.pagination import PER_PAGE_CHOICES, paginate_queryset
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.text import get_valid_filename
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.core.ratelimit import RateLimitExceeded, consume
from apps.core.validators import validate_store_image
from apps.dashboard.decorators import owner_required, role_required, store_panel_required
from apps.notifications.services import send_test_notification
from apps.subscriptions.services import get_current_subscription

from .forms import (
    DomainAddForm, NotificationSettingsForm, StaffEditForm, StaffInviteForm,
    StaffProfileForm, StoreSettingsForm,
)
from .models import Shift, Store, StoreDomain, StoreMembership
from .services import store_menu_url

DAY_FIELDS = [
    ('sat', 'شنبه'),
    ('sun', 'یکشنبه'),
    ('mon', 'دوشنبه'),
    ('tue', 'سه‌شنبه'),
    ('wed', 'چهارشنبه'),
    ('thu', 'پنجشنبه'),
    ('fri', 'جمعه'),
]
DAY_BY_KEY = dict(DAY_FIELDS)


# --------------------------------------------------------------------------- #
# Staff
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager')
def staff_list(request):
    store = request.panel_store
    memberships_qs = store.memberships.select_related('user').order_by('role', 'joined_at')
    page_obj, page_links, per_page = paginate_queryset(memberships_qs, request, 20)

    if request.method == 'POST':
        form = StaffInviteForm(request.POST)
        if form.is_valid():
            from django.contrib.auth import get_user_model

            User = get_user_model()
            phone = form.cleaned_data['phone']
            role = form.cleaned_data['role']

            if store.memberships.filter(user__phone=phone).exists():
                messages.error(request, 'این شماره قبلاً به فروشگاه اضافه شده است.')
            else:
                user, _created = User.objects.get_or_create(
                    phone=phone, defaults={
                        'is_active': True,
                        'first_name': (form.cleaned_data.get('first_name') or '').strip(),
                        'last_name': (form.cleaned_data.get('last_name') or '').strip(),
                    },
                )
                StoreMembership.objects.create(
                    store=store, user=user, role=role,
                    status=StoreMembership.Status.INVITED,
                )
                log_action(
                    action='store.staff.invited', request=request, store=store,
                    object_type='StoreMembership', object_id=user.pk,
                    data={'phone': phone, 'role': role},
                )
                messages.success(
                    request,
                    'عضو اضافه شد؛ با ورود با همین شماره، دسترسی او فعال می‌شود.',
                )
                return redirect('staff_list')
    else:
        form = StaffInviteForm()

    return render(
        request,
        'dashboard/staff.html',
        {'form': form, 'memberships': page_obj,
            'page_obj': page_obj,
            'page_links': page_links,
            'per_page': per_page,
            'per_page_choices': PER_PAGE_CHOICES, 'panel_section': 'staff'},
    )


@store_panel_required
@role_required('owner', 'manager')
def staff_edit(request, membership_id):
    """Change a member's display name without ever touching their phone."""
    store = request.panel_store
    membership = get_object_or_404(
        StoreMembership.objects.select_related('user'), pk=membership_id, store=store,
    )
    user = membership.user
    if request.method == 'POST':
        form = StaffEditForm(request.POST)
        if form.is_valid():
            user.first_name = (form.cleaned_data.get('first_name') or '').strip()
            user.last_name = (form.cleaned_data.get('last_name') or '').strip()
            user.save(update_fields=['first_name', 'last_name'])
            log_action(
                action='store.staff.name_changed', request=request, store=store,
                object_type='StoreMembership', object_id=membership.pk,
                data={'user_id': user.pk, 'first_name': user.first_name,
                      'last_name': user.last_name},
            )
            messages.success(request, 'نام عضو بهروزرسانی شد.')
            return redirect('staff_list')
    else:
        form = StaffEditForm(initial={
            'first_name': user.first_name, 'last_name': user.last_name,
        })
    return render(request, 'dashboard/staff_edit.html', {
        'form': form,
        'membership': membership,
        'panel_section': 'staff',
    })


@store_panel_required
def profile_edit(request):
    """«پروفایل من» — self-service team card shown on the public about page.

    Every panel role may edit their own card; the phone and the store role
    stay out of reach (one phone = one cafe, PRD 4.6).
    """
    store = request.panel_store
    membership = request.panel_membership
    user = membership.user

    if request.method == 'POST':
        form = StaffProfileForm(request.POST, request.FILES)
        if form.is_valid():
            user.first_name = form.cleaned_data['first_name'].strip()
            user.last_name = form.cleaned_data['last_name'].strip()
            user.save(update_fields=['first_name', 'last_name'])

            membership.title = form.cleaned_data['title'].strip()
            membership.bio = form.cleaned_data['bio'].strip()
            membership.show_on_menu = form.cleaned_data['show_on_menu']
            photo = form.cleaned_data.get('photo')
            if photo:
                membership.photo = photo
            elif photo is False:  # the "clear" checkbox was ticked
                membership.photo = None
            membership.save(update_fields=['title', 'bio', 'show_on_menu', 'photo'])

            log_action(
                action='store.staff.profile_updated', request=request, store=store,
                object_type='StoreMembership', object_id=membership.pk,
                data={'title': membership.title, 'show_on_menu': membership.show_on_menu},
            )
            messages.success(request, 'پروفایل شما ذخیره شد.')
            return redirect('profile_edit')
    else:
        form = StaffProfileForm(initial={
            'first_name': user.first_name,
            'last_name': user.last_name,
            'title': membership.title,
            'bio': membership.bio,
            'show_on_menu': membership.show_on_menu,
        })

    return render(request, 'dashboard/profile.html', {
        'form': form,
        'membership': membership,
        'about_url': reverse('menu_about', args=[store.slug]),
        'panel_section': 'profile',
    })


@owner_required
@require_POST
def staff_change_role(request, membership_id):
    store = request.panel_store
    membership = store.memberships.filter(pk=membership_id).first()
    if membership is None:
        raise PermissionDenied
    new_role = request.POST.get('role')
    if new_role not in tuple(StoreMembership.Role.values):
        raise PermissionDenied
    if (membership.role == StoreMembership.Role.OWNER
            and new_role != StoreMembership.Role.OWNER
            and store.memberships.filter(role=StoreMembership.Role.OWNER).count() == 1):
        messages.error(request, 'امکان تنزل آخرین مالک وجود ندارد؛ ابتدا مالک دیگری اضافه کنید.')
        return redirect('staff_list')
    old_role = membership.role
    membership.role = new_role
    if membership.status == StoreMembership.Status.INVITED:
        membership.status = StoreMembership.Status.ACTIVE
        membership.save(update_fields=['role', 'status'])
    else:
        membership.save(update_fields=['role'])
    log_action(
        action='store.staff.role_changed', request=request, store=store,
        object_type='StoreMembership', object_id=membership.pk,
        data={'from': old_role, 'to': new_role, 'user': membership.user.phone},
    )
    messages.success(request, 'نقش عضو به‌روزرسانی شد.')
    return redirect('staff_list')


@owner_required
@require_POST
def staff_remove(request, membership_id):
    store = request.panel_store
    membership = store.memberships.filter(pk=membership_id).first()
    if membership is None:
        raise PermissionDenied
    if (membership.role == StoreMembership.Role.OWNER
            and store.memberships.filter(role=StoreMembership.Role.OWNER).count() == 1):
        messages.error(request, 'آخرین مالک فروشگاه قابل حذف نیست.')
        return redirect('staff_list')
    log_action(
        action='store.staff.removed', request=request, store=store,
        object_type='StoreMembership', object_id=membership.pk,
        data={'user': membership.user.phone, 'role': membership.role},
    )
    membership.delete()
    messages.success(request, 'عضو حذف شد.')
    return redirect('staff_list')


@store_panel_required
@role_required('owner', 'manager', 'staff')
def shift_list(request):
    store = request.panel_store
    shifts = store.shifts.select_related('staff').order_by('date', 'staff')
    staff_memberships = (
        store.memberships.filter(status=StoreMembership.Status.ACTIVE)
        .select_related('user')
        .order_by('user__first_name', 'user__phone')
    )
    return render(request, 'dashboard/shifts.html', {
        'shifts': shifts,
        'staff_memberships': staff_memberships,
        'panel_section': 'staff',
    })


@store_panel_required
@role_required('owner', 'manager', 'staff')
def shift_create(request):
    store = request.panel_store
    staff_memberships = (
        store.memberships.filter(status=StoreMembership.Status.ACTIVE)
        .select_related('user').order_by('user__first_name', 'user__phone')
    )
    if request.method == 'POST':
        staff_id = int(request.POST.get('staff') or 0)
        membership = store.memberships.filter(
            pk=staff_id, status=StoreMembership.Status.ACTIVE,
        ).first()
        shift_date = parse_date((request.POST.get('date') or '').strip())
        start_raw = (request.POST.get('start_time') or '').strip()
        end_raw = (request.POST.get('end_time') or '').strip()
        start_time = datetime.strptime(start_raw, '%H:%M').time() if start_raw else None
        end_time = datetime.strptime(end_raw, '%H:%M').time() if end_raw else None
        if membership is None:
            messages.error(request, 'عضو فعال برای ثبت شیفت انتخاب نشده است.')
        elif shift_date is None:
            messages.error(request, 'تاریخ شیفت را انتخاب کنید.')
        elif start_time is None or end_time is None:
            messages.error(request, 'زمان شروع و پایان شیفت را تنظیم کنید.')
        elif end_time <= start_time:
            messages.error(request, 'زمان پایان باید بعد از زمان شروع باشد.')
        else:
            shift = Shift.objects.create(
                store=store, staff=membership.user, date=shift_date,
                start_time=start_time, end_time=end_time,
            )
            log_action(
                action='store.shift.created', request=request, store=store,
                object_type='Shift', object_id=shift.pk,
            )
            messages.success(request, 'برنامه شیفت ثبت شد.')
            return redirect('staff_shifts')
    return render(request, 'dashboard/shifts.html', {
        'shifts': store.shifts.select_related('staff').order_by('date', 'staff'),
        'staff_memberships': staff_memberships,
        'panel_section': 'staff',
        'form': None,
    })


# --------------------------------------------------------------------------- #
# Custom domain
# --------------------------------------------------------------------------- #
@owner_required
def domain_list(request):
    store = request.panel_store
    if request.method == 'POST':
        form = DomainAddForm(request.POST)
        if form.is_valid():
            domain = form.cleaned_data['domain']
            if StoreDomain.objects.filter(domain=domain).exists():
                form.add_error('domain', 'این دامنه قبلاً به فروشگاه دیگری متصل است.')
            else:
                StoreDomain.objects.create(
                    store=store,
                    domain=domain,
                    verification_token=secrets.token_urlsafe(32),
                )
                log_action(
                    action='store.domain.added', request=request, store=store,
                    object_type='StoreDomain', object_id=domain,
                )
                messages.success(
                    request,
                    'دامنه اضافه شد. رکورد TXT زیر را در تنظیمات DNS دامنه خود اضافه و سپس «بررسی تأیید» را بزنید.',
                )
                return redirect('domain_list')
    else:
        form = DomainAddForm()

    return render(
        request,
        'dashboard/domain.html',
        {
            'form': form,
            'domains': store.domains.all(),
            'menu_url': store_menu_url(store),
            'panel_section': 'domain',
        },
    )


@owner_required
@require_POST
def domain_verify(request, domain_id):
    store = request.panel_store
    domain = store.domains.filter(pk=domain_id).first()
    if domain is None:
        raise PermissionDenied

    result = _check_txt_record(domain.domain, f'_menusazi-verify.{domain.domain}',
                               domain.verification_token)
    if result is True:
        domain.verified_at = timezone.now()
        domain.save(update_fields=['verified_at'])
        log_action(
            action='store.domain.verified', request=request, store=store,
            object_type='StoreDomain', object_id=domain.domain,
        )
        messages.success(request, 'دامنه با موفقیت تأیید شد.')
    else:
        messages.error(
            request,
            'رکورد TXT پیدا نشد یا هنوز منتشر نشده است. ('
            + (result if isinstance(result, str) else 'کمی بعد دوباره تلاش کنید.') + ')',
        )
    return redirect('domain_list')


@owner_required
@require_POST
def domain_delete(request, domain_id):
    store = request.panel_store
    domain = store.domains.filter(pk=domain_id).first()
    if domain is None:
        raise PermissionDenied
    log_action(
        action='store.domain.removed', request=request, store=store,
        object_type='StoreDomain', object_id=domain.domain,
    )
    domain.delete()
    messages.success(request, 'دامنه حذف شد.')
    return redirect('domain_list')


def _check_txt_record(domain, record_name, expected):
    """Return True when the TXT record matches; a string error otherwise."""
    try:
        import dns.resolver
    except ImportError:
        return 'بررسی DNS نیازمند بسته dnspython است.'
    try:
        answers = dns.resolver.resolve(record_name, 'TXT')
    except dns.resolver.NXDOMAIN:
        return 'رکوردی با این نام وجود ندارد.'
    except Exception as exc:  # noqa: BLE001 — DNS errors vary widely
        return f'خطا در استعلام DNS: {exc}'
    for rdata in answers:
        value = ''.join(rdata.strings) if hasattr(rdata, 'strings') else str(rdata)
        if expected in value:
            return True
    return 'مقدار رکورد TXT با توکن تأیید مطابقت ندارد.'


# --------------------------------------------------------------------------- #
# Store settings
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager')
def store_settings(request):
    store = request.panel_store

    if request.method == 'POST':
        form = StoreSettingsForm(request.POST, request.FILES, instance=store)
        if form.is_valid():
            form.save()
            # Working hours
            hours = {}
            for key, persian in DAY_FIELDS:
                hours[persian] = {
                    'open': request.POST.get(f'day_{key}_open') or '09:00',
                    'close': request.POST.get(f'day_{key}_close') or '23:00',
                    'closed': request.POST.get(f'day_{key}_closed') == 'on',
                }
            store.working_hours = hours
            store.save(update_fields=['working_hours', 'updated_at'])
            log_action(
                action='store.settings.updated', request=request, store=store,
                object_type='Store', object_id=store.pk,
            )
            messages.success(request, 'تنظیمات فروشگاه ذخیره شد.')
            return redirect('store_settings')
    else:
        form = StoreSettingsForm(instance=store)

    hours = store.working_hours or {}
    day_rows = [
        {
            'key': key,
            'label': persian,
            'cfg': hours.get(persian) or {'open': '09:00', 'close': '23:00', 'closed': False},
        }
        for key, persian in DAY_FIELDS
    ]
    return render(
        request,
        'dashboard/settings_store.html',
        {
            'form': form,
            'day_rows': day_rows,
            'menu_url': store_menu_url(store),
            'panel_section': 'settings',
        },
    )


@store_panel_required
@role_required('owner', 'manager')
@require_POST
def about_image_upload(request):
    """Image endpoint for the «درباره ما» Quill editor in the store settings.

    The bytes are inspected by the shared validator (real JPEG/PNG/WebP, max
    5 MB, no SVG) and the file is stored under its own store folder so one
    tenant can never reach another one's media.
    """
    try:
        consume('image_upload', f'user:{request.user.pk}')
    except RateLimitExceeded as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=429)
    store = request.panel_store
    image = request.FILES.get('image')
    if image is None:
        return JsonResponse({'ok': False, 'error': 'فایل تصویر ارسال نشده است.'}, status=400)

    try:
        validate_store_image(image)
    except ValidationError as exc:
        return JsonResponse({'ok': False, 'error': ' '.join(exc.messages)}, status=400)

    name = get_valid_filename((image.name or 'image').replace('\\', '/').split('/')[-1])
    stem, _, ext = name.rpartition('.')
    ext = ext.lower() if ext else ''
    if ext not in {'jpg', 'jpeg', 'png', 'webp'}:
        ext, name = 'jpg', f'{stem or "image"}.jpg'
    image.name = f'{secrets.token_hex(6)}.{ext}'

    path = f'about_images/{store.pk}/{image.name}'
    stored = default_storage.save(path, image)
    log_action(
        action='store.about_image_uploaded', request=request, store=store,
        object_type='Store', object_id=store.pk, data={'path': stored},
    )
    return JsonResponse({'ok': True, 'url': settings.MEDIA_URL + stored})


# --------------------------------------------------------------------------- #
# Order notifications (SMS + Telegram)
# --------------------------------------------------------------------------- #
@store_panel_required
@role_required('owner', 'manager')
def notification_settings(request):
    store = request.panel_store

    if request.method == 'POST':
        action = request.POST.get('action')
        if action in ('test_sms', 'test_telegram'):
            channel = 'sms' if action == 'test_sms' else 'telegram'
            ok, message = send_test_notification(store, channel)
            (messages.success if ok else messages.error)(request, message)
            log_action(
                action='store.notification.test', request=request, store=store,
                object_type='Store', object_id=store.pk,
                data={'channel': channel, 'success': ok},
            )
            return redirect('notification_settings')

        form = NotificationSettingsForm(request.POST, instance=store)
        if form.is_valid():
            form.save()
            log_action(
                action='store.notifications.updated', request=request, store=store,
                object_type='Store', object_id=store.pk,
                data={
                    'sms': bool(store.sms_notifications_enabled),
                    'telegram': bool(store.telegram_notifications_enabled),
                },
            )
            messages.success(request, 'تنظیمات اعلانها ذخیره شد.')
            return redirect('notification_settings')
    else:
        form = NotificationSettingsForm(instance=store)

    return render(
        request,
        'dashboard/notifications.html',
        {
            'form': form,
            'subscription': get_current_subscription(store),
            'bot_username': getattr(settings, 'TELEGRAM_BOT_USERNAME', ''),
            'recent_logs': store.notification_logs.select_related('order')[:12],
            'panel_section': 'notifications',
        },
    )

