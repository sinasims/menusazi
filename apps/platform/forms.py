import json

from django import forms

from apps.subscriptions.models import SubscriptionPlan


class PlanForm(forms.ModelForm):
    features_text = forms.CharField(
        label='مزایا (هر ردیف یک مورد)',
        required=False,
        widget=forms.Textarea(attrs={'class': 'input', 'rows': 4}),
        help_text='مثلاً: آیتم نامحدود\nزیردامنه اختصاصی',
    )
    limits_json = forms.CharField(
        label='محدودیت‌ها (JSON)',
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'input text-left', 'dir': 'ltr', 'rows': 4,
            'placeholder': '{"products": 30, "staff": 2, "custom_domain": false}',
        }),
        help_text='عدد یا false برای بدون محدودیت. کلیدهای رایج: products, staff, categories, sms_quota, ai_quota, custom_domain, hide_branding',
    )

    class Meta:
        model = SubscriptionPlan
        fields = [
            'name', 'slug', 'description', 'price', 'duration_days',
            'is_trial', 'is_active', 'sort',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input'}),
            'slug': forms.TextInput(attrs={'class': 'input text-left', 'dir': 'ltr'}),
            'description': forms.Textarea(attrs={'class': 'input', 'rows': 3}),
            'price': forms.NumberInput(attrs={'class': 'input'}),
            'duration_days': forms.NumberInput(attrs={'class': 'input'}),
            'sort': forms.NumberInput(attrs={'class': 'input w-24'}),
            'is_trial': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'rounded'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['features_text'].initial = '\n'.join(self.instance.features or [])
            self.fields['limits_json'].initial = json.dumps(
                self.instance.limits or {}, ensure_ascii=False, indent=2,
            )

    def clean_limits_json(self):
        raw = self.cleaned_data.get('limits_json') or ''
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise forms.ValidationError('JSON معتبر نیست.') from exc
        if not isinstance(data, dict):
            raise forms.ValidationError('محدودیت‌ها باید یک شیء JSON باشد.')
        return data

    def save(self, commit=True):
        plan = super().save(commit=False)
        plan.features = [
            line.strip()
            for line in (self.cleaned_data.get('features_text') or '').splitlines()
            if line.strip()
        ]
        plan.limits = self.cleaned_data.get('limits_json') or {}
        if commit:
            plan.save()
        return plan
