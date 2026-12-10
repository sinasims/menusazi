"""Theme / appearance editor in the store panel."""
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.dashboard.decorators import owner_required, role_required, store_panel_required

from .forms import ThemeEditorForm
from .models import StoreTheme, Theme
from .services import apply_preset, get_or_create_store_theme

SECTION_LABELS = {'about': 'درباره ما', 'hours': 'ساعات کاری', 'contact': 'اطلاعات تماس'}


@store_panel_required
@role_required('owner', 'manager')
def theme_editor(request):
    store = request.panel_store
    theme = get_or_create_store_theme(store)

    if request.method == 'POST':
        form = ThemeEditorForm(request.POST, request.FILES, instance=theme)
        if form.is_valid():
            form.save()
            log_action(
                action='theme.updated', request=request, store=store,
                object_type='StoreTheme', object_id=theme.pk,
            )
            messages.success(request, 'ظاهر منو ذخیره شد؛ تغییرات بلافاصله اعمال می‌شود.')
            return redirect('theme_editor')
    else:
        form = ThemeEditorForm(instance=theme)

    sections = [
        {'key': key, 'label': SECTION_LABELS.get(key, key)}
        for key in (theme.section_order or ['about', 'hours', 'contact'])
    ]
    return render(
        request,
        'dashboard/theme.html',
        {
            'form': form,
            'theme': theme,
            'sections': sections,
            'presets': Theme.objects.filter(is_active=True),
            'panel_section': 'theme',
        },
    )


@owner_required
@require_POST
def theme_apply_preset(request, preset_id):
    store = request.panel_store
    preset = Theme.objects.filter(pk=preset_id, is_active=True).first()
    if preset is None:
        messages.error(request, 'قالب پیدا نشد.')
        return redirect('theme_editor')
    apply_preset(store, preset)
    log_action(
        action='theme.preset_applied', request=request, store=store,
        object_type='Theme', object_id=preset.pk, data={'preset': preset.slug},
    )
    messages.success(request, f'قالب «{preset.name}» اعمال شد.')
    return redirect('theme_editor')


@owner_required
@require_POST
def theme_move_section(request):
    """Move a footer section up/down in section_order."""
    store = request.panel_store
    theme = get_or_create_store_theme(store)
    key = request.POST.get('section')
    direction = request.POST.get('direction')
    order = list(theme.section_order or ['about', 'hours', 'contact'])
    if key in order:
        index = order.index(key)
        target = index - 1 if direction == 'up' else index + 1
        if 0 <= target < len(order):
            order[index], order[target] = order[target], order[index]
            theme.section_order = order
            theme.save(update_fields=['section_order', 'updated_at'])
    return redirect('theme_editor')
