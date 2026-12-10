"""Forms for the inventory section of the store panel."""
from django import forms

from apps.catalog.models import Product

from .models import Ingredient, RecipeItem, StockMovement


class IngredientForm(forms.ModelForm):
    class Meta:
        model = Ingredient
        fields = ['name', 'unit', 'barcode', 'current_stock', 'min_stock', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً شیر'}),
            'unit': forms.TextInput(attrs={'class': 'input', 'placeholder': 'مثلاً لیتر'}),
            'barcode': forms.TextInput(attrs={'class': 'input', 'dir': 'ltr', 'placeholder': 'کد بارکد'}),
            'current_stock': forms.NumberInput(attrs={'class': 'input', 'step': '0.01'}),
            'min_stock': forms.NumberInput(attrs={'class': 'input', 'step': '0.01'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'rounded'}),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store

    def clean_current_stock(self):
        value = self.cleaned_data['current_stock']
        if value < 0:
            raise forms.ValidationError('موجودی نمیتواند منفی باشد.')
        return value

    def clean_min_stock(self):
        value = self.cleaned_data['min_stock']
        if value < 0:
            raise forms.ValidationError('حد هشدار نمیتواند منفی باشد.')
        return value

    def clean(self):
        cleaned = super().clean()
        name = cleaned.get('name')
        if self.store is not None and name:
            duplicate = Ingredient.objects.filter(
                store=self.store, name__iexact=name,
            ).exclude(pk=self.instance.pk).exists()
            if duplicate:
                self.add_error('name', 'مادهای با این نام در فروشگاه وجود دارد.')
        return cleaned


class StockMovementForm(forms.ModelForm):
    """Manual stock entry — order usage is written by the service, not here."""

    MANUAL_KINDS = (
        StockMovement.Kind.INBOUND,
        StockMovement.Kind.WASTE,
        StockMovement.Kind.ADJUSTMENT,
    )

    class Meta:
        model = StockMovement
        fields = ['ingredient', 'kind', 'quantity', 'note']
        widgets = {
            'ingredient': forms.Select(attrs={'class': 'input'}),
            'kind': forms.Select(attrs={'class': 'input'}),
            'quantity': forms.NumberInput(attrs={'class': 'input', 'step': '0.01'}),
            'note': forms.Textarea(attrs={'class': 'input', 'rows': 3}),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store
        self.fields['kind'].choices = [
            (kind.value, kind.label) for kind in self.MANUAL_KINDS
        ]
        if store is not None:
            self.fields['ingredient'].queryset = Ingredient.objects.filter(
                store=store, is_active=True,
            ).order_by('name')

    def clean_quantity(self):
        quantity = self.cleaned_data['quantity']
        kind = self.cleaned_data.get('kind')
        if kind == StockMovement.Kind.ADJUSTMENT:
            if quantity == 0:
                raise forms.ValidationError('برای تنظیم دستی مقدار نباید صفر باشد.')
        elif quantity <= 0:
            raise forms.ValidationError('برای ورودی و ضایعات مقدار باید مثبت باشد.')
        return quantity


class RecipeItemForm(forms.ModelForm):
    class Meta:
        model = RecipeItem
        fields = ['ingredient', 'quantity']
        widgets = {
            'ingredient': forms.Select(attrs={'class': 'input'}),
            'quantity': forms.NumberInput(attrs={'class': 'input', 'step': '0.01'}),
        }

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = Ingredient.objects.filter(is_active=True).order_by('name')
        if store is not None:
            queryset = queryset.filter(store=store)
        self.fields['ingredient'].queryset = queryset

    def clean_quantity(self):
        quantity = self.cleaned_data['quantity']
        if quantity <= 0:
            raise forms.ValidationError('مقدار مصرف باید بیشتر از صفر باشد.')
        return quantity


RecipeItemInlineFormSet = forms.inlineformset_factory(
    Product,
    RecipeItem,
    form=RecipeItemForm,
    fields=('ingredient', 'quantity'),
    extra=2,
    can_delete=True,
)
