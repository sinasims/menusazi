"""Seed the demo store with variants / modifier groups for the new menu UI.

Safe to run repeatedly: it only creates rows that do not exist yet.
"""
import json
import os
import struct
import sys
import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')
django.setup()

from apps.catalog.models import ModifierGroup, ModifierOption, Product, ProductVariant
from apps.tenants.models import Store

store = Store.objects.filter(slug='cafe').first()
if not store:
    raise SystemExit('demo store not found')

VARIANTS = {
    'اسپرسو': [('تک شات', 0), ('دو شات', 20000)],
    'کاپوچینو': [('کوچک', 0), ('بزرگ', 25000)],
    'لاته': [('سرد', 0), ('گرم', 0)],
    'براونی': [('تکه کوچک', 0), ('تکه بزرگ', 18000)],
}
GROUPS = {
    'اسپرسو': ('شیرینکننده', 1, [('بدون شکر', 0), ('شکر', 0), ('عسل', 15000)]),
    'کاپوچینو': ('طعمدهنده', 2, [('وانیل', 10000), ('دارچین', 5000), ('شکلات', 12000)]),
    'لاته': ('نوع شیر', 1, [('شیر معمولی', 0), ('شیر جو', 15000), ('شیر بادام', 18000)]),
    'چیزکیک': ('سس رویه', 1, [('توتفرنگی', 0), ('شکلات', 0)]),
}

for name, options in VARIANTS.items():
    product = Product.objects.filter(store=store, name=name).first()
    if not product or product.variants.exists():
        continue
    for i, (label, delta) in enumerate(options):
        ProductVariant.objects.create(
            store=store, product=product, name=label, price_delta=delta, sort=i,
        )

for name, (group_name, max_select, options) in GROUPS.items():
    product = Product.objects.filter(store=store, name=name).first()
    if not product:
        continue
    group, created = ModifierGroup.objects.get_or_create(
        store=store, name=group_name,
        defaults={'max_select': max_select, 'min_select': 0, 'required': False, 'sort': 0},
    )
    product.modifier_groups.add(group)
    if not created:
        continue
    for i, (label, delta) in enumerate(options):
        ModifierOption.objects.create(group=group, name=label, price_delta=delta, sort=i)

print('variants:', ProductVariant.objects.filter(store=store).count())
print('modifier groups:', ModifierGroup.objects.filter(store=store).count())

# A tiny valid GLB (single triangle) used only to verify the 3-D viewer path.
glb_dir = os.path.join('media', 'catalog', 'models')
os.makedirs(glb_dir, exist_ok=True)
glb_path = os.path.join(glb_dir, 'demo-cube.glb')
if not os.path.exists(glb_path):
    positions = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    binary = struct.pack('<9f', *positions)
    doc = {
        'asset': {'version': '2.0', 'generator': 'KafeYar demo'},
        'scene': 0,
        'scenes': [{'nodes': [0]}],
        'nodes': [{'mesh': 0}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
        'buffers': [{'byteLength': len(binary)}],
        'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(binary)}],
        'accessors': [{
            'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3',
            'min': [0.0, 0.0, 0.0], 'max': [1.0, 1.0, 0.0],
        }],
    }
    chunk_json = json.dumps(doc, separators=(',', ':')).encode('utf-8')
    chunk_json += b' ' * ((4 - len(chunk_json) % 4) % 4)
    chunk_bin = binary + b'\x00' * ((4 - len(binary) % 4) % 4)
    total = 12 + 8 + len(chunk_json) + 8 + len(chunk_bin)
    with open(glb_path, 'wb') as fh:
        fh.write(struct.pack('<III', 0x46546C67, 2, total))
        fh.write(struct.pack('<II', len(chunk_json), 0x4E4F534A))
        fh.write(chunk_json)
        fh.write(struct.pack('<II', len(chunk_bin), 0x004E4942))
        fh.write(chunk_bin)
    print('created', glb_path)
else:
    print('GLB already present')
