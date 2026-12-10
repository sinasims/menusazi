"""Phone + OTP authentication (PRD section 5)."""
from django.contrib import messages
from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.core.ratelimit import RateLimitExceeded, rate_limit

from .forms import OtpForm, PhoneForm
from .models import OTPChallenge, User, normalize_phone
from .services import (
    InvalidOTP,
    OTPError,
    activate_invited_memberships,
    get_or_create_user_by_phone,
    request_otp,
    safe_next_url,
    verify_otp,
)

SESSION_OTP_KEY = 'otp_challenge'


def _resolve_next(request):
    return safe_next_url(request.POST.get('next') or request.GET.get('next'))


def login_view(request):
    if request.user.is_authenticated:
        return redirect(_resolve_next(request) or '/dashboard/')

    # Rate limit on login page itself (prevent brute force on the page)
    try:
        rate_limit(request, 'login_page')
    except RateLimitExceeded as exc:
        return render(
            request,
            'auth/login.html',
            {'form': PhoneForm(), 'error': str(exc)},
            status=429,
        )

    error = None
    if request.method == 'POST':
        form = PhoneForm(request.POST)
        if form.is_valid():
            ip = request.META.get('REMOTE_ADDR')
            try:
                challenge, dev_code = request_otp(
                    form.cleaned_data['phone'], OTPChallenge.Purpose.LOGIN, ip
                )
            except OTPError as exc:
                error = str(exc)
            else:
                request.session[SESSION_OTP_KEY] = {
                    'id': challenge.pk,
                    'phone': challenge.phone,
                    'purpose': challenge.purpose,
                    'next': _resolve_next(request),
                    'dev_code': dev_code,
                }
                return redirect('auth_verify')
    else:
        form = PhoneForm()

    return render(request, 'auth/login.html', {'form': form, 'error': error})


def verify_view(request):
    session_data = request.session.get(SESSION_OTP_KEY)
    if not session_data:
        return redirect('auth_login')

    error = None
    if request.method == 'POST':
        form = OtpForm(request.POST)
        if form.is_valid():
            try:
                verify_otp(
                    session_data['phone'],
                    form.cleaned_data['code'],
                    session_data['purpose'],
                    ip=request.META.get('REMOTE_ADDR'),
                )
            except InvalidOTP as exc:
                error = str(exc)
            except OTPError as exc:
                error = str(exc)
            else:
                user, _created = get_or_create_user_by_phone(session_data['phone'])
                if not user.is_active:
                    messages.error(request, 'حساب شما غیرفعال شده است.')
                    return redirect('auth_login')
                login(request, user)
                activate_invited_memberships(user)
                request.session.pop(SESSION_OTP_KEY, None)
                log_action(
                    action='auth.login', request=request, actor=user,
                    object_type='User', object_id=user.pk,
                )
                next_url = session_data.get('next')
                if not next_url:
                    next_url = (
                        '/dashboard/'
                        if user.store_memberships.exists()
                        else '/register/'
                    )
                return redirect(next_url)
    else:
        form = OtpForm()

    context = {
        'form': form,
        'error': error,
        'phone': session_data['phone'],
        'dev_code': session_data.get('dev_code') or '',
        'ttl': request.session.get(f'{SESSION_OTP_KEY}_ttl'),
    }
    return render(request, 'auth/verify.html', context)


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        log_action(action='auth.logout', request=request)
    logout(request)
    request.session.flush()
    return redirect('/')
