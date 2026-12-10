from django import forms
from django.contrib import admin
from django.core.files.uploadedfile import UploadedFile

from apps.core.validators import validate_store_image, _reencode_image, _detect_image

from .models import (
    Category,
    ModifierGroup,
    ModifierOption,
    Product,
    ProductImage,
    ProductVariant,
)


class ProductImageAdminForm(forms.ModelForm):
    """Make the transparent-background rule impossible to miss in admin."""

    class Meta:
        model = ProductImage
        fields = '__all__'
        help_texts = {
            'image': 'مهم: فقط تصویر بدون پسزمینه (PNG/WebP با آلفا) آپلود کنید؛ '
                     'عکسهای سفید پسزمینه در منوی تاریک زشت دیده میشوند.',
        }

    def clean_image(self):
        """Convert uploaded product image to WebP before saving."""
        image = self.cleaned_data.get('image')
        if image and isinstance(image, UploadedFile):
            kind = _detect_image(image.read(16))
            image.seek(0)
            if kind in ('jpeg', 'png', 'webp'):
                _reencode_image(image, kind)
        return image


class ProductAdminForm(forms.ModelForm):
    """Admin hint for clean, cut-out food photography + optional GLB model."""

    class Meta:
        model = Product
        fields = '__all__'
        help_texts = {
            'image': 'مهم: فقط عکس بدون پسزمینه (PNG/WebP با قسمت شفاف) آپلود کنید. '
                     'عکس با پسزمینه سفید در منوی لوکس تاریک جلوه خوبی ندارد.',
            'model_3d': 'اختیاری: فایل تکفایلی .glb تا 20MB؛ در مدال جزئیات قابل چرخش است.',
        }

    def clean_image(self):
        """Convert uploaded product image to WebP before saving."""
        image = self.cleaned_data.get('image')
        if image and isinstance(image, UploadedFile):
            kind = _detect_image(image.read(16))
            image.seek(0)
            if kind in ('jpeg', 'png', 'webp'):
                _reencode_image(image, kind)
        return image


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1
    form = ProductImageAdminForm


class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 1


class ModifierOptionInline(admin.TabularInline):
    model = ModifierOption
    extra = 2


class CategoryAdminForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = '__all__'

    def clean_image(self):
        """Convert uploaded category image to WebP before saving."""
        image = self.cleaned_data.get('image')
        if image and isinstance(image, UploadedFile):
            kind = _detect_image(image.read(16))
            image.seek(0)
            if kind in ('jpeg', 'png', 'webp'):
                _reencode_image(image, kind)
        return image


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    form = CategoryAdminForm
    list_display = ('name', 'store', 'sort', 'is_active', 'updated_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'store__slug')


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm
    list_display = ('name', 'store', 'category', 'price', 'sale_price', 'is_published', 'updated_at')
    list_filter = ('is_published', 'store')
    search_fields = ('name', 'store__slug')
    inlines = [ProductImageInline, ProductVariantInline]


@admin.register(ModifierGroup)
class ModifierGroupAdmin(admin.ModelAdmin):
    list_display = ('name', 'store', 'min_select', 'max_select', 'required', 'is_active')
    inlines = [ModifierOptionInline]
