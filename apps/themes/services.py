def get_or_create_store_theme(store):
    """Return the store's theme, creating it from the first active preset."""
    from .models import StoreTheme, Theme

    theme, _created = StoreTheme.objects.get_or_create(store=store)
    if theme.theme_id is None:
        preset = Theme.objects.filter(is_active=True).order_by('sort').first()
        if preset:
            defaults = preset.defaults or {}
            theme.theme = preset
            theme.primary_color = defaults.get('primary_color', theme.primary_color)
            theme.accent_color = defaults.get('accent_color', theme.accent_color)
            if defaults.get('dark_mode'):
                theme.dark_mode = defaults['dark_mode']
            theme.save()
    return theme


def apply_preset(store, preset):
    """Apply a Theme preset to the store, keeping logo/cover images."""
    theme = get_or_create_store_theme(store)
    defaults = preset.defaults or {}
    theme.theme = preset
    theme.primary_color = defaults.get('primary_color', theme.primary_color)
    theme.accent_color = defaults.get('accent_color', theme.accent_color)
    if defaults.get('dark_mode'):
        theme.dark_mode = defaults['dark_mode']
    if defaults.get('font'):
        theme.font = defaults['font']
    theme.save()
    return theme
