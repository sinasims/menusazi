from django import forms

from apps.core.fields import JalaliDateField

from .models import Order, Reservation, StoreOrderSettings


class ReservationForm(forms.ModelForm):
    reserve_date = JalaliDateField(label='تاریخ رزرو')

    class Meta:
        model = Reservation
        fields = ['table', 'customer_name', 'phone', 'reserve_date', 'reserve_time',
                  'party_size', 'note']
        widgets = {
            'customer_name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام و نام خانوادگی'}),
            'phone': forms.TextInput(attrs={'class': 'input', 'dir': 'ltr', 'placeholder': '09xxxxxxxxx'}),
            'reserve_time': forms.TimeInput(attrs={'class': 'input', 'type': 'time'}),
            'party_size': forms.NumberInput(attrs={'class': 'input', 'min': 1, 'max': 50}),
            'note': forms.Textarea(attrs={'class': 'input', 'rows': 2, 'placeholder': 'توضیحات اختیاری'}),
            'table': forms.Select(attrs={'class': 'input'}),
        }


class OrderSettingsForm(forms.ModelForm):
    class Meta:
        model = StoreOrderSettings
        fields = [
            'table_ordering_enabled', 'pickup_enabled', 'delivery_enabled',
            'online_enabled', 'cod_enabled', 'counter_enabled',
            'reservation_enabled', 'delivery_fee', 'min_order_amount',
            'merchant_id', 'gateway_mode',
        ]
        widgets = {
            'delivery_fee': forms.NumberInput(attrs={'class': 'input', 'min': 0}),
            'min_order_amount': forms.NumberInput(attrs={'class': 'input', 'min': 0}),
            'merchant_id': forms.TextInput(attrs={'class': 'input', 'dir': 'ltr',
                                                  'placeholder': 'اختیاری — خالی = تنظیمات سرور'}),
            'gateway_mode': forms.Select(attrs={'class': 'input'}),
        }


class OrderStatusForm(forms.Form):
    """Small inline form for the orders list; choices are restricted server-side."""

    status = forms.ChoiceField(
        label='وضعیت سفارش',
        widget=forms.Select(attrs={'class': 'input w-auto py-1.5 text-xs'}),
    )

    def __init__(self, *args, choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].choices = [
            (value, label) for value, label in choices
        ]


class OrderPaymentStatusForm(forms.Form):
    """Inline payment-status form; only server-approved transitions are offered."""

    payment_status = forms.ChoiceField(
        label='وضعیت پرداخت',
        widget=forms.Select(attrs={'class': 'input w-auto py-1.5 text-xs'}),
    )

    def __init__(self, *args, choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['payment_status'].choices = [
            (value, label) for value, label in choices
        ]
        self.fields['payment_status'].widget.attrs.setdefault('aria-label', 'وضعیت پرداخت')
