"""Form fields that accept Jalali dates while storing Gregorian values."""
from datetime import date, datetime

from django import forms

from .jalali import combine_jalali, format_jalali, parse_jalali_date


class JalaliDateInput(forms.TextInput):
    input_type = 'text'

    def __init__(self, attrs=None):
        options = {
            'class': 'input jalali-input',
            'dir': 'ltr',
            'inputmode': 'numeric',
            'placeholder': '۱۴۰۵/۰۹/۱۰',
            'autocomplete': 'off',
            'data-jalali': 'date',
        }
        options.update(attrs or {})
        super().__init__(attrs=options)

    def format_value(self, value):
        if isinstance(value, (date, datetime)):
            return format_jalali(value)
        return super().format_value(value)


class JalaliDateField(forms.DateField):
    widget = JalaliDateInput
    default_error_messages = {
        'invalid': 'تاریخی معتبر وارد کنید (مثلاً ۱۴۰۵/۰۹/۱۰).',
    }

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        parsed = parse_jalali_date(value)
        if parsed is None:
            raise forms.ValidationError(self.error_messages['invalid'], code='invalid')
        return parsed


class JalaliDateTimeInput(forms.TextInput):
    input_type = 'text'

    def __init__(self, attrs=None):
        options = {
            'class': 'input jalali-input',
            'dir': 'ltr',
            'inputmode': 'numeric',
            'placeholder': '۱۴۰۵/۰۹/۱۰',
            'autocomplete': 'off',
            'data-jalali': 'date',
        }
        options.update(attrs or {})
        super().__init__(attrs=options)

    def format_value(self, value):
        if isinstance(value, (date, datetime)):
            return format_jalali(value)
        if isinstance(value, str) and value:
            parsed = parse_jalali_date(value.split('T', 1)[0])
            if parsed is not None:
                return format_jalali(parsed)
        return super().format_value(value)

    def value_from_datadict(self, data, files, name):
        raw = data.get(name)
        if raw in (None, ''):
            return ''
        parsed = combine_jalali(raw, data.get(name + '_time') or '00:00')
        # Hand a Gregorian ISO value to DateTimeField; invalid input is left
        # untouched so the field raises its Persian validation error.
        return parsed.strftime('%Y-%m-%dT%H:%M') if parsed else str(raw)

    def render(self, name, value, attrs=None, renderer=None):
        main = super().render(name, value, attrs, renderer)
        clock = ''
        if isinstance(value, datetime):
            clock = value.strftime('%H:%M')
        elif isinstance(value, str) and 'T' in value:
            clock = value.split('T', 1)[1][:5]
        time_input = forms.TimeInput(attrs={
            'class': 'input jalali-time',
            'dir': 'ltr',
            'aria-label': 'ساعت',
            'data-jalali-time-for': name,
        })
        return main + time_input.render(name + '_time', clock, renderer=renderer)


class JalaliDateTimeField(forms.DateTimeField):
    widget = JalaliDateTimeInput
    default_error_messages = {
        'invalid': 'تاریخ یا ساعت معتبر وارد کنید (مثلاً ۱۴۰۵/۰۹/۱۰ و ۱۴:۳۰).',
    }
