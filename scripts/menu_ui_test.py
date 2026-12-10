"""Verification suite for the new cinematic public menu (post-redesign)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from PIL import Image  # noqa: E402
from apps.catalog.admin import ProductAdminForm  # noqa: E402
from apps.catalog.forms import ProductForm  # noqa: E402
from apps.catalog.models import Product  # noqa: E402
from apps.catalog.utils import normalize_terms  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


# The demo GLB is an unreferenced fixture (no product points at it), so the
# nightly orphan-media cleanup legitimately moves it to backups/. Rebuild it
# on demand instead of letting the suite depend on that file surviving.
DEMO_GLB = os.path.join(ROOT, 'media', 'catalog', 'models', 'demo-cube.glb')


def ensure_demo_glb():
    """Write the tiny single-triangle GLB used by the 3-D viewer test."""
    import json
    import struct

    if os.path.exists(DEMO_GLB):
        return
    os.makedirs(os.path.dirname(DEMO_GLB), exist_ok=True)
    positions = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    binary = struct.pack('<9f', *positions)
    doc = {
        'asset': {'version': '2.0', 'generator': 'menusazi demo'},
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
    with open(DEMO_GLB, 'wb') as fh:
        fh.write(struct.pack('<III', 0x46546C67, 2, total))
        fh.write(struct.pack('<II', len(chunk_json), 0x4E4F534A))
        fh.write(chunk_json)
        fh.write(struct.pack('<II', len(chunk_bin), 0x004E4942))


# Prefer the seeded demo store; manual funnel tests may leave other active
# stores behind without menu data.
store = Store.objects.filter(status=Store.Status.ACTIVE, slug='cafe').first()
if store is None:
    store = Store.objects.filter(status=Store.Status.ACTIVE).first()
check('active store exists', store is not None, store.slug if store else '')
html = Client().get(f'/m/{store.slug}/').content.decode('utf-8')
check('menu page returns HTML', '<html' in html, f'{len(html)} bytes')

for asset in ['src/menu-lux.css', 'vendor/gsap.min.js', 'vendor/ScrollTrigger.min.js',
              'src/menu-cart.js', 'src/menu-3d-scroll.js', 'src/menu-experience.js',
              'src/menu-reviews.js', 'src/menu-qty-stepper.js']:
    path = os.path.join(ROOT, 'static', *asset.split('/'))
    check(f'asset exists: {asset}', os.path.exists(path) and os.path.getsize(path) > 100,
          f'{os.path.getsize(path)} bytes' if os.path.exists(path) else 'missing')
    check(f'asset linked: {asset}', asset in html)

for marker in ['id="product-modal"', 'data-detail', 'class="surface mlx-card"',
               'id="cart-sheet"', 'id="cart-lines"', 'id="place-order"',
               'id="reserve-sheet"', 'id="pm-media"', 'modelViewerUrl']:
    check(f'menu markup: {marker}', marker in html)

# The cart must never promise more than the store has: the menu publishes the
# per-product stock and menu-cart.js caps every "+" against it (the server
# re-validates and reserves on submit).
any_stock = Product.objects.filter(store=store, stock__isnull=False).exists()
check('menu publishes product stock', ('data-stock=' in html) == any_stock,
      f'expected={any_stock}')


def read_src(rel):
    with open(os.path.join(ROOT, 'static', *rel.split('/')), encoding='utf-8') as fh:
        return fh.read()


check('cart JS exposes stockLeft()', 'stockLeft' in read_src('src/menu-cart.js'))
check('cart JS caps the add button', 'فقط ' in read_src('src/menu-cart.js'))
check('card stepper honours stock', 'stockLeft' in read_src('src/menu-qty-stepper.js'))
check('modal stepper honours stock', 'stockLeft' in read_src('src/menu-experience.js'))
check('CSS dims capped quantity buttons',
      '[data-inc]:disabled' in read_src('src/menu-lux.css'))
check('menu loads bumped cart script', 'menu-cart.js?v=20261205g' in html)
check('menu loads bumped stepper script', 'menu-qty-stepper.js?v=20261204b' in html)

# ---- stock feedback: a refused add must never fail silently ---------------- #
cart_js = read_src('src/menu-cart.js')
check('cart JS toasts a refused add', 'function toast(' in cart_js and 'mlx-toast' in cart_js)
check('cart JS explains a stock-full cart', 'در سبد شماست' in cart_js)
check('cart JS owns one stock-message helper', 'stockMessage' in cart_js)
check('cart JS watches the low-stock threshold', 'STOCK[id] < 5' in cart_js)
check('menu ships a polite live-region toast', 'id="mlx-toast"' in html
      and 'aria-live="polite"' in html)
check('toast honours prefers-reduced-motion',
      'prefers-reduced-motion' in read_src('src/menu-lux.css') and '.mlx-toast' in read_src('src/menu-lux.css'))
check('modal stepper reports the cap', 'stockMessage' in read_src('src/menu-experience.js'))
check('card stepper explains a greyed +', 'stockMessage' in read_src('src/menu-qty-stepper.js'))

card_tpl = open(os.path.join(ROOT, 'templates', 'publicmenu', 'partials', 'product_card.html'),
                encoding='utf-8').read()
check('card markup carries the low-stock chip',
      'mlx-tag--low' in card_tpl and 'دونه باقی مونده' in card_tpl and 'p.stock < 5' in card_tpl)
check('low-stock chip styles ship', '.mlx-tag--low' in read_src('src/menu-lux.css'))
check('promo shelf keeps the low-stock chip',
      ':not(.mlx-tag--low)' in read_src('src/menu-lux.css'))
scarce = Product.objects.filter(store=store, stock__gt=0, stock__lt=5).exists()
check('low-stock chip renders when a product is scarce',
      ('mlx-tag--low' in html) == scarce, f'expected={scarce}')

# Sold-out cart lines: the cart re-checks stock with the read-only snapshot
# endpoint, badges the line ناموجود and leaves it out of the total/payload.
probe = Product.objects.filter(store=store).first()
resp = Client().get(f'/m/{store.slug}/stock/', {'ids': str(probe.pk)})
stock_data = resp.json() if resp.status_code == 200 else {}
check('stock endpoint answers ok', resp.status_code == 200 and stock_data.get('ok'),
      str(resp.status_code))
check('stock endpoint reports the product',
      str(probe.pk) in (stock_data.get('stock') or {}), str(stock_data))
check('stock endpoint hides other stores',
      Client().get(f'/m/{store.slug}/stock/', {'ids': '999999'}).json().get('stock') == {})
check('menu links the stock endpoint', 'stockUrl' in html)
check('cart JS refreshes stock', 'refreshStock' in read_src('src/menu-cart.js'))
check('cart JS badges sold-out lines', 'ناموجود' in read_src('src/menu-cart.js'))
check('cart JS keeps sold-out lines out of the payload', 'availableLines()' in read_src('src/menu-cart.js'))

# Contrast: the cart sheet is always dark, so its name/price colours must be
# fixed light values — not theme-dependent Tailwind classes or raw --brand.
cart_src = read_src('src/menu-cart.js')
lux_src = read_src('src/menu-lux.css')
check('cart line uses a dedicated name class', 'mlx-line-name' in cart_src)
check('cart line uses a dedicated price class', 'mlx-line-price' in cart_src)
check('cart line drops theme-dependent stone colours',
      'text-stone-700 dark:text-stone-200' not in cart_src)
check('cart name colour is a bright fixed value', '#f7f3ec' in lux_src)
check('cart price colour is a bright fixed value', '#f3d9a4' in lux_src)

for field in ['image', 'model_3d', 'tags', 'allergens']:
    check(f'store product form has {field}', field in ProductForm().fields)
check('admin warns about transparent images', 'بدون پسزمینه' in ProductAdminForm().fields['image'].help_text)
check('admin explains GLB upload', '.glb' in ProductAdminForm().fields['model_3d'].help_text)

products = list(Product.objects.filter(store=store))
check('demo products have cut-out images', all(bool(p.image) for p in products), f'{len(products)} products')
for p in products:
    if not p.image:
        continue
    with Image.open(p.image.path) as im:
        # Accept both WebP (new uploads) and PNG (existing seeded images) with RGBA mode for transparency
        check(f'Alpha format: {p.name}', im.format in ('WEBP', 'PNG') and im.mode == 'RGBA',
              f'{im.format} {im.mode} {im.size}')

glb = os.path.join(ROOT, 'media', 'catalog', 'models', 'demo-cube.glb')
ensure_demo_glb()
check('demo GLB exists (3-D capability test)', os.path.exists(glb))
if os.path.exists(glb):
    with open(glb, 'rb') as fh:
        check('demo GLB is valid GLB', fh.read(4) == b'glTF')

# tags / allergens normalisation (no more "['محبوب']" -> "[\"['محبوب']\"]")
check('terms: plain comma text', normalize_terms('محبوب, جدید') == ['محبوب', 'جدید'])
check('terms: Persian comma text', normalize_terms('شیر، گلوتن') == ['شیر', 'گلوتن'])
check('terms: legacy stringified list', normalize_terms("['محبوب']") == ['محبوب'])
check('terms: legacy list inside list', normalize_terms(["['محبوب']"]) == ['محبوب'])
check('terms: JSON-style string', normalize_terms('["محبوب", "جدید"]') == ['محبوب', 'جدید'])

p = Product.objects.get(id=1)
p.tags = ["['محبوب']"]  # in-memory legacy value, do not save
check('legacy DB value renders clean in form',
      ProductForm(instance=p, store=store).fields['tags'].initial == 'محبوب')

data = {
    'name': p.name, 'category': p.category_id or '', 'description': p.description,
    'price': p.price, 'sale_price': '', 'prep_time_minutes': '', 'stock': '',
    'sort': p.sort, 'is_published': 'on',
    'tags': "['محبوب']", 'allergens': 'شیر، گلوتن',
}
form = ProductForm(data, instance=p, store=store)
check('product form valid with legacy tag text', form.is_valid(), str(dict(form.errors)))
if form.is_valid():
    saved = form.save(commit=False)  # in-memory only
    check('form normalizes tags on save', saved.tags == ['محبوب'], repr(saved.tags))
    check('form normalizes allergens on save', saved.allergens == ['شیر', 'گلوتن'], repr(saved.allergens))

# ---- sort control + «پرفروش‌ترین‌ها» ---------------------------------- #
import re  # noqa: E402

from apps.analytics.services import product_sales  # noqa: E402
from apps.themes.models import StoreTheme  # noqa: E402

menu_html = html  # the menu page rendered at the top of this script
check('menu offers a sort control', 'id="menu-sort"' in menu_html)
for option in ['default', 'price-asc', 'price-desc', 'name', 'sales']:
    check(f'sort option offered: {option}', f'value="{option}"' in menu_html)
check('menu offers the in-stock filter', 'id="menu-stock-only"' in menu_html)
check('cards publish their sales count', 'data-sales=' in menu_html)
check('every card carries a sales number',
      all(value.isdigit() for value in re.findall(r'data-sales="([^"]*)"', menu_html)),
      str(re.findall(r'data-sales="([^"]*)"', menu_html)[:6]))

sales = product_sales(store)
check('sales aggregation maps product id -> quantity',
      isinstance(sales, dict) and sales
      and all(isinstance(key, int) and isinstance(value, int) and value > 0
              for key, value in sales.items()),
      str(dict(list(sales.items())[:3])))

# The shelf is ranked: first card must hold the biggest quantity.
best_html = menu_html.split('id="best-sellers"', 1)[-1].split('</section>', 1)[0]
best_ids = re.findall(r'data-id="(\d+)"', best_html)
best_qty = [int(re.search(rf'data-id="{pid}"[^>]*data-sales="(\d+)"', best_html).group(1))
            for pid in best_ids]
check('best sellers section is ranked by sales',
      best_ids and best_qty == sorted(best_qty, reverse=True), str(list(zip(best_ids, best_qty))))
check('best sellers ranks the top seller first',
      best_ids and int(best_ids[0]) in sales
      and sales[int(best_ids[0])] == max(sales.values()), str(best_ids[:3]))
check('best sellers never lists an unsold product',
      all(q > 0 for q in best_qty), str(best_qty))
check('best sellers shelf is excluded from re-sorting', 'data-no-sort' in best_html)
# The shelf must never read as a second copy of the product cards: it ships
# compact promo cards, and on phones it becomes a horizontal snap slider.
lux = read_src('src/menu-lux.css')
check('shelf grid carries the promo layout class', 'mlx-grid--shelf' in html)
check('shelf cards drop the product-card detail blocks',
      all(token in lux for token in ('.mlx-card.mlx-card--sm .mlx-desc,',
                                     '.mlx-card.mlx-card--sm .mlx-mods,',
                                     '.mlx-card.mlx-card--sm .mlx-variants,')))
check('shelf turns into a snap slider on mobile',
      '@media (max-width: 767px)' in lux and 'scroll-snap-type: x mandatory' in lux
      and 'flex: 0 0 64%' in lux and 'scroll-snap-align: start' in lux)
check('cards still render in the category sections too',
      menu_html.count('data-id="1"') >= 2, str(menu_html.count('data-id="1"')))
# Django's ``{# ... #}`` comment is single-line only: a multi-line one leaks
# its text straight into the page. The card partial must never do that.
check('product card partial leaks no template comment',
      'One product card' not in menu_html and '{#' not in menu_html)

# The theme switch must really hide the shelf.
theme = StoreTheme.objects.get(store=store)
original_flag = theme.show_best_sellers
try:
    theme.show_best_sellers = False
    theme.save(update_fields=['show_best_sellers'])
    without_best = Client().get(f'/m/{store.slug}/').content.decode('utf-8')
    check('theme flag hides the best sellers shelf',
          'id="best-sellers"' not in without_best)
finally:
    theme.show_best_sellers = original_flag
    theme.save(update_fields=['show_best_sellers'])

# ---- public «دربارهٔ ما» page ------------------------------------------- #
from django.test import Client  # noqa: E402
from apps.core.sanitize_html import sanitize_html  # noqa: E402
from apps.tenants.models import StoreMembership  # noqa: E402

original_about = store.about_rich
hidden_membership = store.memberships.filter(
    status=StoreMembership.Status.ACTIVE, show_on_menu=True,
).first()
original_flag = hidden_membership.show_on_menu if hidden_membership else None

store.about_rich = (
    '<h2>قصهٔ ما</h2>'
    '<p onclick="alert(1)">دوست داریم قهوه تازه برشته شود</p>'
    '<script>alert(2)</script>'
    '<a href="javascript:alert(3)">لینک بد</a>'
    '<a href="https://example.com">لینک خوب</a>'
    '<img src="/media/stores/logos/hero.jpg" onerror="alert(4)">'
)
store.save(update_fields=['about_rich'])
if hidden_membership:
    hidden_membership.show_on_menu = False
    hidden_membership.save(update_fields=['show_on_menu'])

try:
    about_url = f'/m/{store.slug}/about/'
    resp = Client().get(about_url)
    about_html = resp.content.decode('utf-8')
    check('about page returns HTML', resp.status_code == 200 and '<html' in about_html,
          f'{resp.status_code}, {len(about_html)} bytes')

    check('about page renders the store heading', store.name in about_html)
    check('about page renders the rich heading', '<h2>قصهٔ ما</h2>' in about_html)
    check('about page strips event handlers', 'onclick' not in about_html
          and 'onerror' not in about_html)
    check('about page drops scripts', 'alert(2)' not in about_html)
    check('about page refuses javascript: links', 'javascript:alert(3)' not in about_html)
    check('about page keeps safe links',
          'href="https://example.com"' in about_html)
    check('about page keeps media images',
          '/media/stores/logos/hero.jpg' in about_html)

    # Sanitising is idempotent and survives malformed input.
    once = sanitize_html(store.about_rich)
    check('sanitiser output is stable', sanitize_html(once) == once)

    check('about page shows the team section', 'تیم ما' in about_html)
    expected_team = store.memberships.filter(
        status=StoreMembership.Status.ACTIVE, show_on_menu=True,
    ).count()
    shown_cards = about_html.count('class="ab-member mlx-glass"')
    check('about page lists exactly the visible members',
          shown_cards == expected_team, f'{shown_cards}/{expected_team}')

    menu_html = Client().get(f'/m/{store.slug}/').content.decode('utf-8')
    check('menu links to the about page', f'/m/{store.slug}/about/' in menu_html)
    check('menu footer offers the about page', 'بیشتر بخوانید' in menu_html)
    check('about page links back to the menu', f'/m/{store.slug}/' in about_html)
finally:
    store.about_rich = original_about
    store.save(update_fields=['about_rich'])
    if hidden_membership and original_flag is not None:
        hidden_membership.show_on_menu = original_flag
        hidden_membership.save(update_fields=['show_on_menu'])

# The panel editor ships with Quill vendored locally (no CDN).
for rel in ['vendor/quill/quill.js', 'vendor/quill/quill.snow.css']:
    path = os.path.join(ROOT, 'static', *rel.split('/'))
    check(f'asset exists: {rel}', os.path.exists(path) and os.path.getsize(path) > 10_000,
          f'{os.path.getsize(path)} bytes' if os.path.exists(path) else 'missing')
check('public page never references a CDN',
      'cdn.jsdelivr.net' not in about_html and 'unpkg.com' not in about_html)

passed = sum(results)
print(f'\n{passed}/{len(results)} checks passed')
sys.exit(0 if passed == len(results) else 1)
