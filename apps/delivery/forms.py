"""Store-panel forms for zones, couriers and the delivery board."""
import re

from django import forms

from apps.accounts.models import User, normalize_phone
from apps.tenants.models import StoreMembership

from .models import Courier, Delivery, DeliveryZone
from .services import ALLOWED_TRANSITIONS


class DeliveryZoneForm(forms.ModelForm):
    class Meta:
        model = DeliveryZone
        fields = [
            'name', 'fee', 'min_order', 'free_over', 'estimated_minutes', 'is_active',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً منطقه ۱'}),
            'fee': forms.NumberInput(attrs={'class': 'input', 'min': 0, 'dir': 'ltr'}),
            'min_order': forms.NumberInput(attrs={'class': 'input', 'min': 0, 'dir': 'ltr'}),
            'free_over': forms.NumberInput(attrs={'class': 'input', 'min': 0, 'dir': 'ltr'}),
            'estimated_minutes': forms.NumberInput(attrs={'class': 'input', 'min': 1}),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store

    def clean(self):
        cleaned = super().clean()
        if self.store is not None and cleaned.get('name'):
            duplicates = DeliveryZone.objects.filter(store=self.store, name=cleaned['name'])
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                self.add_error('name', 'منطقهای با این نام قبلاً تعریف شده است.')
        return cleaned


class CourierForm(forms.ModelForm):
    class Meta:
        model = Courier
        fields = ['name', 'phone', 'user', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام پیک'}),
            'phone': forms.TextInput(attrs={'class': 'input', 'dir': 'ltr', 'placeholder': '09xxxxxxxxx'}),
            'user': forms.Select(attrs={'class': 'input'}),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store
        if store is not None:
            self.fields['user'].queryset = User.objects.filter(
                store_memberships__store=store,
                store_memberships__status=StoreMembership.Status.ACTIVE,
            ).distinct()
        else:
            self.fields['user'].queryset = User.objects.none()

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data.get('phone'))
        if not re.match(r'^09\d{9}$', phone):
            raise forms.ValidationError('شماره موبایل معتبر وارد کنید.')
        return phone

    def clean(self):
        cleaned = super().clean()
        if (self.store is not None and cleaned.get('user')
                and not self.store.memberships.filter(
                    user=cleaned['user'], status=StoreMembership.Status.ACTIVE,
                ).exists()):
            self.add_error('user', 'حساب کاربری انتخابشده عضو فعال این فروشگاه نیست.')
        return cleaned


class DeliveryAssignForm(forms.Form):
    """Assign (or reassign) a courier from the delivery board."""

    courier = forms.ModelChoiceField(
        queryset=Courier.objects.none(), label='پیک',
        widget=forms.Select(attrs={'class': 'input'}),
    )
    note = forms.CharField(
        required=False, label='توضیحات ارسال',
        widget=forms.Textarea(attrs={'class': 'input', 'rows': 2}),
    )

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['courier'].queryset = Courier.objects.filter(
            store=store, is_active=True,
        ) if store is not None else Courier.objects.none()


class DeliveryStatusForm(forms.Form):
    """Only offer status changes allowed from the current state."""

    status = forms.ChoiceField(label='تغییر وضعیت', choices=())
    note = forms.CharField(
        required=False, label='توضیحات ارسال',
        widget=forms.Textarea(attrs={'class': 'input', 'rows': 2}),
    )

    def __init__(self, *args, current_status=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_status = current_status
        next_statuses = ALLOWED_TRANSITIONS.get(current_status, set())
        self.fields['status'].choices = [
            (value, label) for value, label in Delivery.Status.choices
            if value in next_statuses
        ]
        self.fields['status'].widget.attrs['class'] = 'input'
