"""Store registration wizard (create a tenant + owner membership)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from apps.audit.services import log_action

from .forms import StoreCreateForm
from .models import Store
from .services import create_store_with_owner
from .slug import validate_slug


@login_required
def register_wizard(request):
    # Preserve the landing-page plan choice across login and registration.
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if not next_url.startswith('/') or next_url.startswith('//') or next_url.startswith('/\\'):
        next_url = ''
    if request.method == 'POST':
        form = StoreCreateForm(request.POST, request.FILES)
        if form.is_valid():
            cleaned = form.cleaned_data
            if Store.objects.filter(slug=cleaned['slug']).exists():
                form.add_error('slug', 'این نامک قبلاً گرفته شده است؛ نامک دیگری انتخاب کنید.')
            else:
                store = create_store_with_owner(
                    user=request.user,
                    name=cleaned['name'],
                    slug=cleaned['slug'],
                    business_type=cleaned['business_type'],
                    phone=cleaned['phone'],
                    city=cleaned['city'],
                    address=cleaned['address'],
                    email=cleaned['email'] or '',
                    description=cleaned['description'] or '',
                    logo=cleaned.get('logo'),
                )
                log_action(
                    action='store.created',
                    request=request,
                    store=store,
                    object_type='Store',
                    object_id=store.pk,
                    data={'slug': store.slug},
                )
                request.session['current_store'] = store.pk
                messages.success(
                    request,
                    f'فروشگاه «{store.name}» ساخته شد و ۱۴ روز پلن آزمایشی فعال است. خوش آمدید!',
                )
                if next_url:
                    return redirect(next_url)
                return redirect('/dashboard/?welcome=1')
    else:
        form = StoreCreateForm(initial={'phone': request.user.phone})

    return render(
        request,
        'tenants/register.html',
        {
            'form': form,
            'step': 2 if request.user.store_memberships.exists() else 1,
        },
    )
