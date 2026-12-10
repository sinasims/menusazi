from django import forms

from .models import StoreTheme


class ThemeEditorForm(forms.ModelForm):
    class Meta:
        model = StoreTheme
        fields = [
            'primary_color', 'accent_color', 'font', 'dark_mode',
            'logo', 'cover', 'favicon_ico', 'favicon_png', 'favicon_svg',
            'show_hero', 'show_about', 'show_hours',
            'show_contact', 'show_search', 'show_branding', 'published',
        ]
        widgets = {
            'primary_color': forms.TextInput(attrs={
                'class': 'input w-24 h-11 p-1', 'type': 'color',
            }),
            'accent_color': forms.TextInput(attrs={
                'class': 'input w-24 h-11 p-1', 'type': 'color',
            }),
            'font': forms.Select(attrs={'class': 'input'}),
            'dark_mode': forms.Select(attrs={'class': 'input'}),
            'logo': forms.ClearableFileInput(attrs={'class': 'input'}),
            'cover': forms.ClearableFileInput(attrs={'class': 'input'}),
            'favicon_ico': forms.ClearableFileInput(attrs={'class': 'input', 'accept': '.ico'}),
            'favicon_png': forms.ClearableFileInput(attrs={'class': 'input', 'accept': '.png'}),
            'favicon_svg': forms.ClearableFileInput(attrs={'class': 'input', 'accept': '.svg'}),
            'show_hero': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'show_about': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'show_hours': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'show_contact': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'show_search': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'show_branding': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'published': forms.CheckboxInput(attrs={'class': 'rounded'}),
        }
        help_texts = {
            'favicon_ico': 'فایل .ico کلاسیک برای مرورگرهای قدیمی (چند رزولوشن در یک فایل).',
            'favicon_png': 'فایل .png (ترجیحاً ۱۹۲×۱۹۲) برای مرورگرهای مدرن.',
            'favicon_svg': 'فایل .svg مقیاس‌پذیر برای نمایش در هر رزولوشنی.',
        }
