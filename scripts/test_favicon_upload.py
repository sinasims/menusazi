#!/usr/bin/env python
"""Test favicon upload via the theme editor form."""
import io
import os
import sys
import struct
import zlib

sys.path.insert(0, r'K:\N DRIVE\Python\Django\MultitanentCafe3')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django
django.setup()

from django.core.files.base import ContentFile
from django.test import Client, RequestFactory
from apps.accounts.models import User
from apps.themes.models import StoreTheme
from apps.themes.forms import ThemeEditorForm
from apps.tenants.models import Store

# Create a minimal valid ICO file (32x32, 1-bit)
def create_test_ico():
    # ICO header: 6 bytes
    # 1 image, 32x32, 1-bit
    ico = bytearray()
    ico.extend(struct.pack('<HHH', 0, 1, 1))  # reserved=0, type=1 (ICO), count=1
    # Image directory entry: 16 bytes
    ico.extend(struct.pack('<BBBBHHII',
        32, 32,  # width, height (0 means 256)
        0, 0,    # color count, reserved
        1, 32,   # planes=1, bits=32 (but we'll use 1-bit BMP)
        0, 22    # size=0 (placeholder), offset=22
    ))
    # BMP header (40 bytes) + 1-bit pixel data
    bmp = bytearray()
    bmp.extend(struct.pack('<IiiHHIIiiII', 40, 32, 64, 1, 1, 0, 0, 0, 0, 0, 0))
    # 32x64 (height doubled for AND mask), 1 bit per pixel = 32*64/8 = 256 bytes
    bmp.extend(b'\x00' * 256)
    ico[-4:] = struct.pack('<I', len(bmp))
    ico.extend(bmp)
    return bytes(ico)

def create_test_png():
    # Minimal 32x32 PNG
    raw = bytearray()
    for y in range(32):
        raw.append(0)
        for x in range(32):
            raw.extend([0xff, 0x00, 0x00, 0xff])  # red
    ihdr = struct.pack('>IIBBBBB', 32, 32, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw))
    png = (
        b'\x89PNG\r\n\x1a\n' +
        struct.pack('>I', 13) + b'IHDR' + ihdr + struct.pack('>I', zlib.crc32(b'IHDR' + ihdr) & 0xffffffff) +
        struct.pack('>I', len(idat)) + b'IDAT' + idat + struct.pack('>I', zlib.crc32(b'IDAT' + idat) & 0xffffffff) +
        struct.pack('>I', 0) + b'IEND' + struct.pack('>I', zlib.crc32(b'IEND') & 0xffffffff)
    )
    return png

def create_test_svg():
    return b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
  <rect fill="#ff0000" width="32" height="32"/>
</svg>'''

def main():
    # Get the store and user
    store = Store.objects.get(slug='cafe')
    user = User.objects.get(phone='09111111111')
    
    # Login
    client = Client()
    client.force_login(user)
    
    # Check current state
    theme = StoreTheme.objects.get(store=store)
    print(f'Before: favicon_ico={theme.favicon_ico}, favicon_png={theme.favicon_png}, favicon_svg={theme.favicon_svg}')
    
    # Upload test files
    ico_content = create_test_ico()
    png_content = create_test_png()
    svg_content = create_test_svg()
    
    response = client.post('/dashboard/theme/', {
        'primary_color': '#874e37',
        'accent_color': '#f59e0b',
        'font': 'vazirmatn',
        'dark_mode': 'auto',
        'show_hero': True,
        'show_about': True,
        'show_hours': True,
        'show_contact': True,
        'show_search': True,
        'show_branding': True,
        'published': True,
        'favicon_ico': ContentFile(ico_content, 'test.ico'),
        'favicon_png': ContentFile(png_content, 'test.png'),
        'favicon_svg': ContentFile(svg_content, 'test.svg'),
    }, HTTP_HOST='localhost')
    
    print(f'POST response: {response.status_code}')
    if response.status_code != 302:
        print(f'Response content: {response.content[:2000]}')
        # Check form errors
        factory = RequestFactory()
        req = factory.post('/dashboard/theme/', {
            'primary_color': '#874e37',
            'accent_color': '#f59e0b',
            'font': 'vazirmatn',
            'dark_mode': 'auto',
            'show_hero': True,
            'show_about': True,
            'show_hours': True,
            'show_contact': True,
            'show_search': True,
            'show_branding': True,
            'published': True,
        })
        req.FILES = {
            'favicon_ico': ContentFile(ico_content, 'test.ico'),
            'favicon_png': ContentFile(png_content, 'test.png'),
            'favicon_svg': ContentFile(svg_content, 'test.svg'),
        }
        form = ThemeEditorForm(req.POST, req.FILES, instance=theme)
        print(f'Form valid: {form.is_valid()}')
        print(f'Form errors: {form.errors}')
    
    # Refresh and check
    theme.refresh_from_db()
    print(f'After: favicon_ico={theme.favicon_ico}, favicon_png={theme.favicon_png}, favicon_svg={theme.favicon_svg}')
    
    # Check public menu
    response = client.get('/m/cafe/', HTTP_HOST='cafe.localhost')
    print(f'Public menu status: {response.status_code}')
    content = response.content.decode('utf-8')
    if 'test.ico' in content or 'test.png' in content or 'test.svg' in content:
        print('SUCCESS: Custom favicon appears in public menu!')
    else:
        print('INFO: Custom favicon not yet visible (may need cache clear or different host)')
        # Check for any favicon tags
        import re
        favicons = re.findall(r'<link[^>]*rel=["\'][^"\']*icon[^"\']*["\'][^>]*href=["\']([^"\']+)', content)
        print(f'Favicon URLs in page: {favicons}')

if __name__ == '__main__':
    main()
