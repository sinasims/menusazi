from django import forms

from .models import normalize_phone


class PhoneForm(forms.Form):
    phone = forms.CharField(
        label='شماره موبایل',
        max_length=15,
        widget=forms.TextInput(attrs={
            'class': 'input text-left text-lg',
            'dir': 'ltr',
            'placeholder': '09121234567',
            'autocomplete': 'tel',
            'autofocus': True,
        }),
    )

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data['phone'])
        if not (phone.startswith('09') and len(phone) == 11 and phone.isdigit()):
            raise forms.ValidationError('شماره موبایل معتبر وارد کنید (مثال: 09121234567).')
        return phone


class OtpForm(forms.Form):
    code = forms.CharField(
        label='کد تأیید',
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={
            'class': 'input text-center text-2xl tracking-[0.5em]',
            'dir': 'ltr',
            'placeholder': '––––––',
            'inputmode': 'numeric',
            'autocomplete': 'one-time-code',
            'autofocus': True,
        }),
    )

    def clean_code(self):
        code = self.cleaned_data['code'].strip()
        if not code.isdigit():
            raise forms.ValidationError('کد فقط شامل رقم است.')
        return code
