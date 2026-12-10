from django import forms

from apps.core.fields import JalaliDateTimeField

from .models import Coupon


class CouponForm(forms.ModelForm):
    starts_at = JalaliDateTimeField(label='زمان شروع', required=False)
    ends_at = JalaliDateTimeField(label='زمان پایان', required=False)

    class Meta:
        model = Coupon
        fields = [
            'code', 'kind', 'value', 'min_order', 'max_discount',
            'starts_at', 'ends_at', 'usage_limit', 'per_customer_limit',
            'product', 'category', 'is_active',
        ]
        widgets = {
            'code': forms.TextInput(attrs={'class': 'input', 'dir': 'ltr', 'placeholder': 'CAFE20'}),
            'kind': forms.Select(attrs={'class': 'input'}),
            'value': forms.NumberInput(attrs={'class': 'input', 'min': '1', 'step': '1'}),
            'min_order': forms.NumberInput(attrs={'class': 'input', 'min': '0', 'step': '1'}),
            'max_discount': forms.NumberInput(attrs={'class': 'input', 'min': '1', 'step': '1'}),
            'usage_limit': forms.NumberInput(attrs={'class': 'input', 'min': '1'}),
            'per_customer_limit': forms.NumberInput(attrs={'class': 'input', 'min': '0'}),
            'product': forms.Select(attrs={'class': 'input'}),
            'category': forms.Select(attrs={'class': 'input'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'rounded'}),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store
        if store is not None:
            self.instance.store = store
            self.fields['product'].queryset = store.products.all()
            self.fields['category'].queryset = store.categories.all()

    def clean_code(self):
        code = self.cleaned_data['code'].strip().upper()
        if not code:
            raise forms.ValidationError('کد تخفیف نمیتواند خالی باشد.')
        if self.store is not None:
            duplicates = Coupon.objects.filter(store=self.store, code__iexact=code)
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError('کد تخفیف دیگری با این نام وجود دارد.')
        return code
