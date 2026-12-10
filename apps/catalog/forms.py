from django import forms
from django.core.files.uploadedfile import UploadedFile

from apps.core.text import clean_plain_text
from apps.core.validators import validate_store_image, _reencode_image, _detect_image

from .models import Category, ModifierGroup, ModifierOption, Product, ProductVariant
from .utils import normalize_terms, terms_to_text


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault('widget', MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        if data is None:
            data = []
        if not isinstance(data, (list, tuple)):
            data = [data]
        return [super().clean(d, initial) for d in data]


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'description', 'image', 'sort', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً قهوه‌های سرد'}),
            'description': forms.Textarea(attrs={'class': 'input', 'rows': 2}),
            'sort': forms.NumberInput(attrs={'class': 'input w-24'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'image': forms.ClearableFileInput(attrs={'class': 'input'}),
        }

    def clean_name(self):
        return clean_plain_text(self.cleaned_data.get('name') or '', max_length=100, multiline=False)

    def clean_description(self):
        return clean_plain_text(self.cleaned_data.get('description') or '', max_length=2000)

    def clean_image(self):
        """Convert uploaded category image to WebP before saving."""
        image = self.cleaned_data.get('image')
        if image and isinstance(image, UploadedFile):
            kind = _detect_image(image.read(16))
            image.seek(0)
            if kind in ('jpeg', 'png', 'webp'):
                _reencode_image(image, kind)
        return image


class ProductForm(forms.ModelForm):
    tags = forms.CharField(
        label='برچسب‌ها', required=False,
        help_text='با ویرگول جدا کنید: جدید, پرفروش',
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'جدید, پرفروش'}),
    )
    allergens = forms.CharField(
        label='آلرژن‌ها', required=False,
        help_text='مثلاً: شیر، گلوتن، آجیل',
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'شیر، گلوتن'}),
    )
    images = MultipleFileField(
        label='تصاویر اضافی', required=False,
        help_text='می‌توانید چند تصویر هم‌زمان انتخاب کنید.',
        widget=MultipleFileInput(attrs={'class': 'input'}),
    )

    class Meta:
        model = Product
        fields = [
            'name', 'category', 'description', 'price', 'sale_price',
            'prep_time_minutes', 'stock', 'image', 'model_3d', 'tags', 'allergens',
            'modifier_groups', 'is_published', 'sort',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً آیس لاته'}),
            'category': forms.Select(attrs={'class': 'input'}),
            'description': forms.Textarea(attrs={'class': 'input', 'rows': 2}),
            'price': forms.NumberInput(attrs={'class': 'input', 'placeholder': '145000'}),
            'sale_price': forms.NumberInput(attrs={'class': 'input', 'placeholder': 'خالی = بدون تخفیف'}),
            'prep_time_minutes': forms.NumberInput(attrs={'class': 'input w-28'}),
            'stock': forms.NumberInput(attrs={'class': 'input w-28', 'placeholder': 'خالی = نامحدود'}),
            'image': forms.ClearableFileInput(attrs={'class': 'input'}),
            'model_3d': forms.ClearableFileInput(attrs={'class': 'input', 'accept': '.glb'}),
            'modifier_groups': forms.CheckboxSelectMultiple,
            'is_published': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'sort': forms.NumberInput(attrs={'class': 'input w-24'}),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store
        if store is not None:
            self.fields['category'].queryset = store.categories.filter(is_active=True)
            self.fields['modifier_groups'].queryset = store.modifier_groups.filter(is_active=True)
        if self.instance and self.instance.pk:
            self.fields['tags'].initial = terms_to_text(self.instance.tags)
            self.fields['allergens'].initial = terms_to_text(self.instance.allergens)

    def clean_price(self):
        price = self.cleaned_data['price']
        if price is not None and price < 0:
            raise forms.ValidationError('قیمت نمی‌تواند منفی باشد.')
        return price


    def clean_name(self):
        return clean_plain_text(self.cleaned_data.get('name') or '', max_length=150, multiline=False)

    def clean_description(self):
        return clean_plain_text(self.cleaned_data.get('description') or '', max_length=4000)
    def clean_sale_price(self):
        sale = self.cleaned_data.get('sale_price')
        if sale is not None and sale <= 0:
            return None
        return sale

    def clean_model_3d(self):
        model = self.cleaned_data.get('model_3d')
        if model and not model.name.lower().endswith('.glb'):
            raise forms.ValidationError('فقط فایل سهبعدی با فرمت .glb پذیرفته میشود.')
        if model and model.size > 20 * 1024 * 1024:
            raise forms.ValidationError('حجم مدل سهبعدی نباید بیشتر از 20MB باشد.')
        return model

    def clean_image(self):
        """Convert uploaded product image to WebP before saving."""
        image = self.cleaned_data.get('image')
        if image and isinstance(image, UploadedFile):
            # Only process newly uploaded files, not existing ones
            kind = _detect_image(image.read(16))
            image.seek(0)
            if kind in ('jpeg', 'png', 'webp'):
                # Convert to WebP using validator logic
                _reencode_image(image, kind)
        return image

    def save(self, commit=True):
        product = super().save(commit=False)
        product.tags = normalize_terms(self.cleaned_data.get('tags'))
        product.allergens = normalize_terms(self.cleaned_data.get('allergens'))
        if commit:
            product.save()
            self.save_m2m()
            for image in self.cleaned_data.get('images') or []:
                if isinstance(image, UploadedFile):
                    product.gallery.create(image=image)
        return product


VariantInlineFormSet = forms.inlineformset_factory(
    Product,
    ProductVariant,
    fields=('name', 'price_delta', 'is_active', 'sort'),
    extra=2,
    can_delete=True,
    widgets={
        'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً حجم بزرگ'}),
        'price_delta': forms.NumberInput(attrs={'class': 'input', 'placeholder': '0'}),
        'is_active': forms.CheckboxInput(attrs={'class': 'rounded'}),
        'sort': forms.NumberInput(attrs={'class': 'input w-20'}),
    },
)


class ModifierGroupForm(forms.ModelForm):
    class Meta:
        model = ModifierGroup
        fields = ['name', 'min_select', 'max_select', 'required', 'sort', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً انتخاب شیر'}),
            'min_select': forms.NumberInput(attrs={'class': 'input w-24'}),
            'max_select': forms.NumberInput(attrs={'class': 'input w-24'}),
            'required': forms.CheckboxInput(attrs={'class': 'rounded'}),
            'sort': forms.NumberInput(attrs={'class': 'input w-24'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'rounded'}),
        }


ModifierOptionInlineFormSet = forms.inlineformset_factory(
    ModifierGroup,
    ModifierOption,
    fields=('name', 'price_delta', 'is_active', 'sort'),
    extra=3,
    can_delete=True,
    widgets={
        'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً شیر کم‌چرب'}),
        'price_delta': forms.NumberInput(attrs={'class': 'input', 'placeholder': '0'}),
        'is_active': forms.CheckboxInput(attrs={'class': 'rounded'}),
        'sort': forms.NumberInput(attrs={'class': 'input w-20'}),
    },
)

# Practically unlimited inline rows (Django 6.1 caps formsets at 2000 by default).
VariantInlineFormSet.absolute_max = 100000
ModifierOptionInlineFormSet.absolute_max = 100000

# New inline variants need the tenant store filled in — the model requires it,
# but it is not a form field. Fill it from the parent product before saving.
_variant_save_new_original = VariantInlineFormSet.save_new


def _variant_save_new_with_store(self, form, commit=True):
    if form.instance.pk is None and form.instance.product_id and not form.instance.store_id:
        form.instance.store_id = form.instance.product.store_id
    return _variant_save_new_original(self, form, commit=commit)


VariantInlineFormSet.save_new = _variant_save_new_with_store

# Forms start empty; rows are created explicitly with the "+ New" buttons.
VariantInlineFormSet.extra = 0
ModifierOptionInlineFormSet.extra = 0
