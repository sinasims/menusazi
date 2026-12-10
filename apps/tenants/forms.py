from django import forms

from apps.core.text import clean_plain_text
from apps.core.validators import validate_store_image

from .models import Store
from .slug import InvalidSlug, validate_slug


class StoreCreateForm(forms.ModelForm):
    class Meta:
        model = Store
        fields = [
            'name', 'slug', 'business_type', 'phone', 'email',
            'city', 'address', 'description', 'logo',
        ]
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'input', 'placeholder': 'مثلاً کافه رُستا',
            }),
            'slug': forms.TextInput(attrs={
                'class': 'input text-left', 'dir': 'ltr', 'placeholder': 'rosta',
            }),
            'business_type': forms.Select(attrs={'class': 'input'}),
            'phone': forms.TextInput(attrs={
                'class': 'input text-left', 'dir': 'ltr', 'placeholder': '09121234567',
            }),
            'email': forms.EmailInput(attrs={
                'class': 'input text-left', 'dir': 'ltr', 'placeholder': 'optional@example.com',
            }),
            'city': forms.TextInput(attrs={'class': 'input', 'placeholder': 'تهران'}),
            'address': forms.Textarea(attrs={
                'class': 'input', 'rows': 2, 'placeholder': 'آدرس فروشگاه (برای سفارش ارسال)',
            }),
            'description': forms.Textarea(attrs={
                'class': 'input', 'rows': 3,
                'placeholder': 'چند جمله درباره فروشگاه شما؛ روی صفحه منو نمایش داده می‌شود.',
            }),
            'logo': forms.ClearableFileInput(attrs={'class': 'input'}),
        }

    def clean_slug(self):
        slug = self.cleaned_data.get('slug', '')
        try:
            return validate_slug(slug)
        except InvalidSlug as exc:
            raise forms.ValidationError(str(exc)) from exc

    def clean_name(self):
        return clean_plain_text(self.cleaned_data.get('name') or '', max_length=120, multiline=False)

    def clean_city(self):
        return clean_plain_text(self.cleaned_data.get('city') or '', max_length=80, multiline=False)

    def clean_address(self):
        return clean_plain_text(self.cleaned_data.get('address') or '', max_length=500)

    def clean_description(self):
        return clean_plain_text(self.cleaned_data.get('description') or '', max_length=2000)

    def clean_phone(self):
        return clean_plain_text(self.cleaned_data.get('phone') or '', max_length=20, multiline=False)

    def clean_email(self):
        return (self.cleaned_data.get('email') or '').strip()


class StoreSettingsForm(StoreCreateForm):
    """Same fields minus slug (the subdomain is immutable after creation).

    Adds the optional map coordinates the public menu footer links with
    («نمایش روی نقشه»); they were on the model but never editable here.
    """

    class Meta(StoreCreateForm.Meta):
        fields = [
            'name', 'business_type', 'phone', 'email',
            'city', 'address', 'description', 'logo',
            'latitude', 'longitude', 'about_rich',
        ]
        widgets = {
            **StoreCreateForm.Meta.widgets,
            'latitude': forms.NumberInput(attrs={
                'class': 'input text-left', 'dir': 'ltr', 'step': 'any',
                'placeholder': '35.6892',
            }),
            'longitude': forms.NumberInput(attrs={
                'class': 'input text-left', 'dir': 'ltr', 'step': 'any',
                'placeholder': '51.3890',
            }),
            # Quill renders this source field; it stays in the DOM for no-JS
            # fallback and for Django's error messages.
            'about_rich': forms.Textarea(attrs={
                'class': 'input about-source', 'style': 'display:none',
            }),
        }

    def clean_latitude(self):
        value = self.cleaned_data.get('latitude')
        if value is not None and not -90 <= value <= 90:
            raise forms.ValidationError('عرض جغرافیایی باید بین -90 تا 90 باشد.')
        return value

    def clean_longitude(self):
        value = self.cleaned_data.get('longitude')
        if value is not None and not -180 <= value <= 180:
            raise forms.ValidationError('طول جغرافیایی باید بین -180 تا 180 باشد.')
        return value


class NotificationSettingsForm(forms.ModelForm):
    """Per-store notification switches, recipients and Telegram chat ID."""

    class Meta:
        model = Store
        fields = [
            'sms_notifications_enabled', 'notification_phone',
            'telegram_notifications_enabled', 'telegram_chat_id',
        ]
        widgets = {
            'sms_notifications_enabled': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'telegram_notifications_enabled': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'notification_phone': forms.TextInput(attrs={
                'class': 'input text-left', 'dir': 'ltr', 'placeholder': '09121234567',
            }),
            'telegram_chat_id': forms.TextInput(attrs={
                'class': 'input text-left', 'dir': 'ltr', 'placeholder': '123456789',
            }),
        }

    def clean_notification_phone(self):
        phone = (self.cleaned_data.get('notification_phone') or '').strip()
        phone = phone.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789'))
        if phone and not (phone.startswith('09') and len(phone) == 11 and phone.isdigit()):
            raise forms.ValidationError('شماره موبایل معتبر وارد کنید (مثال: 09121234567).')
        return phone

    def clean_telegram_chat_id(self):
        chat_id = (self.cleaned_data.get('telegram_chat_id') or '').strip()
        normalized = chat_id[1:] if chat_id.startswith('@') else chat_id.lstrip('-')
        if chat_id and not normalized.isdigit():
            raise forms.ValidationError('شناسه چت تلگرام معتبر نیست (مثال: 123456789).')
        return chat_id

    def clean(self):
        data = super().clean()
        if data.get('sms_notifications_enabled') and not data.get('notification_phone'):
            self.add_error('notification_phone', 'برای فعالسازی پیامک، شماره موبایل را وارد کنید.')
        if data.get('telegram_notifications_enabled') and not data.get('telegram_chat_id'):
            self.add_error('telegram_chat_id', 'برای فعالسازی تلگرام، شناسه چت را وارد کنید.')
        return data


class StaffInviteForm(forms.Form):
    phone = forms.CharField(
        label='شماره موبایل',
        max_length=15,
        widget=forms.TextInput(attrs={
            'class': 'input text-left', 'dir': 'ltr', 'placeholder': '09121234567',
        }),
    )
    first_name = forms.CharField(
        label='نام (اختیاری)', required=False, max_length=60,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام'}),
    )
    last_name = forms.CharField(
        label='نام خانوادگی (اختیاری)', required=False, max_length=60,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام خانوادگی'}),
    )
    role = forms.ChoiceField(
        label='نقش',
        choices=[
            ('manager', 'مدیر'),
            ('staff', 'کارمند (عمومی)'),
            ('kitchen', 'آشپز'),
            ('cashier', 'صندوقدار'),
            ('waiter', 'گارسون'),
            ('courier', 'پیک'),
        ],
        widget=forms.Select(attrs={'class': 'input'}),
    )

    def clean_phone(self):
        phone = self.cleaned_data['phone'].strip().translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789'))
        if not (phone.startswith('09') and len(phone) == 11 and phone.isdigit()):
            raise forms.ValidationError('شماره موبایل معتبر وارد کنید (مثال: 09121234567).')
        return phone



    def clean_first_name(self):
        return clean_plain_text(self.cleaned_data.get('first_name') or '', max_length=120, multiline=False)

    def clean_last_name(self):
        return clean_plain_text(self.cleaned_data.get('last_name') or '', max_length=120, multiline=False)
class StaffEditForm(forms.Form):
    """Edit only the person's name — phone stays immutable (one phone = one cafe)."""

    first_name = forms.CharField(
        label='نام', required=False, max_length=60,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام'}),
    )
    last_name = forms.CharField(
        label='نام خانوادگی', required=False, max_length=60,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام خانوادگی'}),
    )



    def clean_first_name(self):
        return clean_plain_text(self.cleaned_data.get('first_name') or '', max_length=120, multiline=False)

    def clean_last_name(self):
        return clean_plain_text(self.cleaned_data.get('last_name') or '', max_length=120, multiline=False)
class StaffProfileForm(forms.Form):
    """Self-service team card — what a member publishes about themselves.

    The phone and the store role are deliberately absent: neither is the
    member's to change (one phone = one cafe, PRD 4.6).
    """

    first_name = forms.CharField(
        label='نام', required=True, max_length=60,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام'}),
    )
    last_name = forms.CharField(
        label='نام خانوادگی', required=False, max_length=60,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'نام خانوادگی'}),
    )
    title = forms.CharField(
        label='سمت', required=False, max_length=80,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً باریستا یا سرآشپز'}),
        help_text='خالی بماند، در صفحهٔ «درباره ما» همان نقش سازمانی نمایش داده می‌شود.',
    )
    bio = forms.CharField(
        label='معرفی کوتاه', required=False,
        widget=forms.Textarea(attrs={
            'class': 'input', 'rows': 3,
            'placeholder': 'چند خط دربارهٔ خودتان و تخصصتان…',
        }),
    )
    photo = forms.ImageField(
        label='عکس', required=False, validators=[validate_store_image],
        widget=forms.ClearableFileInput(attrs={'class': 'input'}),
    )
    show_on_menu = forms.BooleanField(
        label='کارت من در صفحهٔ «دربارهٔ ما» نمایش داده شود',
        required=False, initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'rounded'}),
    )



    def clean_first_name(self):
        return clean_plain_text(self.cleaned_data.get('first_name') or '', max_length=120, multiline=False)

    def clean_last_name(self):
        return clean_plain_text(self.cleaned_data.get('last_name') or '', max_length=120, multiline=False)

    def clean_bio(self):
        return clean_plain_text(self.cleaned_data.get('bio') or '', max_length=1000, multiline=True)
class DomainAddForm(forms.Form):
    domain = forms.CharField(
        label='دامنه',
        max_length=253,
        widget=forms.TextInput(attrs={
            'class': 'input text-left', 'dir': 'ltr', 'placeholder': 'www.myrestaurant.ir',
        }),
    )

    def clean_domain(self):
        import re

        domain = self.cleaned_data['domain'].strip().lower()
        domain = re.sub(r'^https?://', '', domain).strip('/')
        if domain.startswith('www.'):
            domain = domain[4:]
        if not re.match(r'^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$', domain):
            raise forms.ValidationError('دامنه معتبر وارد کنید (مثال: myrestaurant.ir).')
        return domain
