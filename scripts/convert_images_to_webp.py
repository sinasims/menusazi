#!/usr/bin/env python
"""Convert all existing images to WebP format.

This management command finds all images in media/ that are not WebP
and converts them using the same logic as the upload validator.
"""
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, r'K:\N DRIVE\Python\Django\MultitanentCafe3')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django
django.setup()

from django.core.files.base import ContentFile
from PIL import Image
from apps.catalog.models import Product, ProductImage, Category
from apps.themes.models import StoreTheme
from apps.core.validators import validate_store_image, _reencode_image, _detect_image

def convert_file_field(field_file, model_name, field_name, pk):
    """Convert a single file field to WebP."""
    if not field_file or not field_file.name:
        return False, "No file"
    
    # Skip if already WebP
    if field_file.name.lower().endswith('.webp'):
        return False, "Already WebP"
    
    try:
        # Read the file
        field_file.open('rb')
        content = field_file.read()
        field_file.close()
        
        # Detect original format
        kind = _detect_image(content[:16])
        if kind is None:
            return False, f"Unknown format"
        
        # Create a mock uploaded file for the validator
        from django.core.files.uploadedfile import InMemoryUploadedFile
        test_file = InMemoryUploadedFile(
            file=io.BytesIO(content),
            field_name=field_name,
            name=os.path.basename(field_file.name),
            content_type=f'image/{kind}',
            size=len(content),
            charset=None
        )
        
        # Convert using validator logic
        _reencode_image(test_file, kind)
        
        # Save the converted file
        field_file.delete(save=False)
        field_file.save(
            test_file.name,
            ContentFile(test_file.read()),
            save=True
        )
        
        return True, f"Converted {kind.upper()} -> WebP ({len(content)} -> {test_file.size} bytes)"
        
    except Exception as e:
        return False, f"Error: {e}"


def main():
    import sys
    import codecs
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer)
    
    print("=" * 60)
    print("Converting existing images to WebP...")
    print("=" * 60)
    
    stats = {'converted': 0, 'skipped': 0, 'errors': 0}
    
    # 1. Product main images
    print("\n[Products]")
    for product in Product.objects.exclude(image='').exclude(image=None).iterator():
        converted, msg = convert_file_field(product.image, 'Product', 'image', product.pk)
        if converted:
            stats['converted'] += 1
            print(f"  [OK] Product #{product.pk} ({product.name}): {msg}")
        elif "Already" in msg:
            stats['skipped'] += 1
        else:
            stats['errors'] += 1
            print(f"  [ERR] Product #{product.pk} ({product.name}): {msg}")
    
    # 2. Product gallery images
    print("\n[Product Gallery]")
    for img in ProductImage.objects.exclude(image='').exclude(image=None).iterator():
        converted, msg = convert_file_field(img.image, 'ProductImage', 'image', img.pk)
        if converted:
            stats['converted'] += 1
            print(f"  [OK] Gallery #{img.pk}: {msg}")
        elif "Already" in msg:
            stats['skipped'] += 1
        else:
            stats['errors'] += 1
            print(f"  [ERR] Gallery #{img.pk}: {msg}")
    
    # 3. Category images
    print("\n[Categories]")
    for cat in Category.objects.exclude(image='').exclude(image=None).iterator():
        converted, msg = convert_file_field(cat.image, 'Category', 'image', cat.pk)
        if converted:
            stats['converted'] += 1
            print(f"  [OK] Category #{cat.pk} ({cat.name}): {msg}")
        elif "Already" in msg:
            stats['skipped'] += 1
        else:
            stats['errors'] += 1
            print(f"  [ERR] Category #{cat.pk} ({cat.name}): {msg}")
    
    # 4. StoreTheme logos, covers, favicons
    print("\n[StoreThemes]")
    for theme in StoreTheme.objects.iterator():
        for field_name in ['logo', 'cover', 'favicon_png']:
            field_file = getattr(theme, field_name, None)
            if field_file:
                converted, msg = convert_file_field(field_file, 'StoreTheme', field_name, theme.pk)
                if converted:
                    stats['converted'] += 1
                    print(f"  [OK] Theme #{theme.pk} ({field_name}): {msg}")
                elif "Already" in msg:
                    stats['skipped'] += 1
                else:
                    stats['errors'] += 1
                    print(f"  [ERR] Theme #{theme.pk} ({field_name}): {msg}")
    
    print("\n" + "=" * 60)
    print(f"Converted: {stats['converted']}")
    print(f"Skipped (already WebP): {stats['skipped']}")
    print(f"Errors: {stats['errors']}")
    print("=" * 60)


if __name__ == '__main__':
    main()
