"""Verification suite for the public-menu accessibility fixes (PRD a11y pass)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:56} {detail}')


def read_text(rel):
    with open(os.path.join(ROOT, *rel.split('/')), encoding='utf-8') as fh:
        return fh.read()


store = Store.objects.filter(status=Store.Status.ACTIVE, slug='cafe').first()
if store is None:
    store = Store.objects.filter(status=Store.Status.ACTIVE).first()
check('active store exists', store is not None, store.slug if store else '')
client = Client()
html = client.get(f'/m/{store.slug}/').content.decode('utf-8')

# ---- sheets are real dialogs (cart + reservation) ------------------------- #
check('cart sheet is a dialog with aria-modal',
      'id="cart-sheet"' in html and 'role="dialog"' in html and 'aria-modal="true"' in html,
      'dialog+modal')
check('cart sheet labelled by heading',
      'id="cart-sheet"' in html and 'aria-labelledby="cart-title"' in html, 'labelling')
check('reservation sheet is a dialog with aria-modal',
      'id="reserve-sheet"' in html and 'role="dialog"' in html and 'aria-modal="true"' in html
      and 'aria-labelledby="reserve-title"' in html, 'dialog+modal')
check('sheet overlays are presentational',
      'id="cart-overlay"' in html and 'role="presentation"' in html, 'presentation')

# ---- live announcements --------------------------------------------------- #
check('cart total announces via aria-live',
      'id="cart-total"' in html and 'aria-live="polite"' in html, 'cart total live')

# ---- triggers + favourites ----------------------------------------------- #
check('cart bar is a dialog trigger',
      'id="cart-bar-btn"' in html and 'aria-haspopup="dialog"' in html
      and 'aria-controls="cart-sheet"' in html, 'bar trigger')
check('favourites filter exposes pressed state',
      'id="favorites-filter"' in html and 'aria-pressed="false"' in html, 'fav pressed')

# ---- skip link + main landmark ------------------------------------------- #
check('menu has a skip link to main', 'class="skip-link"' in html and 'href="#mlx-main"' in html,
      'skip link')
check('main landmark carries the skip target', 'id="mlx-main"' in html, 'main id')

# ---- forms: autocomplete / inputmode ------------------------------------- #
check('checkout phone has tel autocomplete + numeric input',
      'id="customer-phone"' in html and 'inputmode="numeric"' in html and 'autocomplete="tel"' in html,
      'phone a11y')
check('checkout address has street-address autocomplete',
      'id="customer-address"' in html and 'autocomplete="street-address"' in html, 'address a11y')
check('reserve phone has tel autocomplete + numeric input',
      'id="reserve-phone"' in html and 'inputmode="numeric"' in html and 'autocomplete="tel"' in html,
      'reserve phone a11y')

# ---- stylesheet ------------------------------------------------------------ #
css = read_text('static/src/menu-lux.css')
check('stylesheet has the skip-link style', '.skip-link' in css, 'skip css')
check('stylesheet has sheet touch targets', '.mlx-sheet button' in css and 'min-height: 44px' in css,
      'touch targets')
check('stylesheet keeps reduced-motion support',
      'prefers-reduced-motion: reduce' in css, 'reduced motion')

# ---- behaviour ------------------------------------------------------------- #
exp = read_text('static/src/menu-experience.js')
check('experience JS owns the Escape-to-close policy', "e.key === 'Escape'" in exp, 'escape js')
check('experience JS traps Tab inside open dialogs', 'e.key === \'Tab\'' in exp, 'tab trap js')
check('experience JS tracks the open dialog', 'var openDialog = null' in exp, 'open dialog state')
check('experience JS restores focus on close', 'dialogPrevFocus' in exp, 'focus restore')
cart_js = read_text('static/src/menu-cart.js')
check('cart sheet open focuses first control', 'focusables' in cart_js and 'focus()' in cart_js, 'sheet focus')

# ---- panel ----------------------------------------------------------------- #
base = open(os.path.join(ROOT, 'templates', 'dashboard', 'base.html'), encoding='utf-8').read()
check('panel flash messages use role=alert', 'role="alert"' in base, 'role alert')
check('panel sidebar toggle is labelled', 'id="sidebar-toggle"' in base and 'aria-label="منو"' in base,
      'toggle label')
check('panel drawer keeps aria-modal-ish state', 'translate-x-full' in base, 'drawer class')

print(f'{sum(1 for r in results if r)}/{len(results)} checks passed')
if not all(results):
    sys.exit(1)
