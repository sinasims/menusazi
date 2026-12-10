"""Forms for the loyalty part of the store panel."""
from django import forms
from django.utils import timezone

from apps.core.fields import JalaliDateTimeField

from .models import Campaign


class PointAdjustmentForm(forms.Form):
    """Signed manual correction with a mandatory reason."""

    points = forms.IntegerField(
        label='تغییر امتیاز (مثبت یا منفی)',
        help_text='مثلاً ۵۰+ یا ۲۰-؛ امتیاز نهایی نمیتواند منفی شود.',
        widget=forms.NumberInput(attrs={'class': 'input', 'dir': 'ltr', 'placeholder': '+50'}),
    )
    note = forms.CharField(
        label='دلیل تعدیل',
        widget=forms.Textarea(attrs={
            'class': 'input', 'rows': 2,
            'placeholder': 'مثلاً جبران خطای ثبت سفارش',
        }),
    )

    def clean_points(self):
        points = self.cleaned_data['points']
        if points == 0:
            raise forms.ValidationError('مقدار تغییر امتیاز نمیتواند صفر باشد.')
        return points


class CampaignForm(forms.ModelForm):
    starts_at = JalaliDateTimeField(label='زمان شروع', required=False)
    ends_at = JalaliDateTimeField(label='زمان پایان', required=False)

    class Meta:
        model = Campaign
        fields = [
            'name', 'message', 'coupon_code', 'inactive_days',
            'starts_at', 'ends_at', 'budget_sms', 'status',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً بازگشت مشتریان قدیمی'}),
            'message': forms.Textarea(attrs={
                'class': 'input', 'rows': 3,
                'placeholder': 'متن پیام را با نام فروشگاه و کد کوپن بنویسید.',
            }),
            'coupon_code': forms.TextInput(attrs={
                'class': 'input', 'dir': 'ltr', 'placeholder': 'اختیاری — مثلاً BACK20',
            }),
            'inactive_days': forms.NumberInput(attrs={'class': 'input', 'min': 0}),
            'budget_sms': forms.NumberInput(attrs={'class': 'input', 'min': 0}),
            'status': forms.Select(attrs={'class': 'input'}),
        }

    def _aware(self, value):
        if value is not None and timezone.is_naive(value):
            return timezone.make_aware(value, timezone.get_current_timezone())
        return value

    def clean_starts_at(self):
        return self._aware(self.cleaned_data.get('starts_at'))

    def clean_ends_at(self):
        return self._aware(self.cleaned_data.get('ends_at'))

    def clean(self):
        cleaned = super().clean()
        starts_at = cleaned.get('starts_at')
        ends_at = cleaned.get('ends_at')
        if starts_at and ends_at and ends_at < starts_at:
            self.add_error('ends_at', 'پایان کمپین نمیتواند قبل از شروع آن باشد.')
        if (cleaned.get('budget_sms') or 0) < 0:
            self.add_error('budget_sms', 'سقف پیامک نمیتواند منفی باشد.')
        return cleaned
