"""Rolled-back integration checks for PRD §14 inventory services.

Run after migrating::

    .venv\\Scripts\\python.exe scripts\\inventory_test.py

Everything happens in one transaction and is rolled back at the end.
"""
import os
import sys
from decimal import Decimal
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402

from apps.catalog.models import Product  # noqa: E402
from apps.inventory.forms import IngredientForm, StockMovementForm  # noqa: E402
from apps.inventory.models import Ingredient, RecipeItem, StockMovement  # noqa: E402
from apps.inventory.services import (  # noqa: E402
    InventoryError, low_stock, reserve_for_order, restore_for_order,
)
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')

        product = Product.objects.filter(store=store, is_published=True).first()
        if product is None:
            product = Product.objects.create(
                store=store, name='محصول دمو انبار', price=10000,
            )
        # Keep the check independent of any recipe created by other scripts.
        RecipeItem.objects.filter(product=product).delete()

        ingredient = Ingredient.objects.create(
            store=store,
            name=f'آرد تست {uuid4().hex[:6]}',
            unit='گرم',
            current_stock=Decimal('100.00'),
            min_stock=Decimal('20.00'),
            is_active=True,
        )
        RecipeItem.objects.create(
            product=product, ingredient=ingredient, quantity=Decimal('10.00'),
        )
        lines = [{'product': product, 'quantity': 2, 'line_total': Decimal('0')}]

        # ---------------------------------------------------------------- #
        # 1. Reservation deducts recipe stock and logs a usage movement.
        # ---------------------------------------------------------------- #
        affected = reserve_for_order(store, lines)
        ingredient.refresh_from_db()
        check('reserve returns affected ingredient', affected == [ingredient.pk], str(affected))
        check('reserve deducts quantity x line qty',
              ingredient.current_stock == Decimal('80.00'),
              f'stock={ingredient.current_stock}')
        usage = StockMovement.objects.filter(
            store=store, ingredient=ingredient, kind=StockMovement.Kind.USAGE,
        )
        check('usage movement written', usage.count() == 1, f'count={usage.count()}')
        check('usage movement quantity is signed negative',
              usage.exists() and usage.first().quantity == Decimal('-20.00'),
              str(usage.first().quantity if usage.exists() else '-'))

        # ---------------------------------------------------------------- #
        # 2. Restoration returns exactly what was deducted, exactly once.
        # ---------------------------------------------------------------- #
        restored = restore_for_order(store, lines)
        ingredient.refresh_from_db()
        check('restore returns affected ingredient', restored == [ingredient.pk], str(restored))
        check('restore puts stock back',
              ingredient.current_stock == Decimal('100.00'),
              f'stock={ingredient.current_stock}')
        inbound = StockMovement.objects.filter(
            store=store, ingredient=ingredient, kind=StockMovement.Kind.INBOUND,
        )
        check('restoration movement written', inbound.count() == 1, f'count={inbound.count()}')

        restore_for_order(store, lines)
        ingredient.refresh_from_db()
        check('second restore is a no-op',
              ingredient.current_stock == Decimal('100.00')
              and StockMovement.objects.filter(
                  store=store, ingredient=ingredient, kind=StockMovement.Kind.INBOUND,
              ).count() == 1,
              f'stock={ingredient.current_stock}')

        # ---------------------------------------------------------------- #
        # 3. Low-stock alerts include stock at or below the threshold.
        # ---------------------------------------------------------------- #
        ingredient.current_stock = Decimal('20.00')
        ingredient.save(update_fields=['current_stock', 'updated_at'])
        check('low_stock includes stock == min_stock',
              low_stock(store).filter(pk=ingredient.pk).exists())
        ingredient.current_stock = Decimal('20.01')
        ingredient.save(update_fields=['current_stock', 'updated_at'])
        check('low_stock excludes stock above min_stock',
              not low_stock(store).filter(pk=ingredient.pk).exists())

        # ---------------------------------------------------------------- #
        # 4. Shortage raises a user-facing InventoryError without changes.
        # ---------------------------------------------------------------- #
        ingredient.current_stock = Decimal('1.00')
        ingredient.save(update_fields=['current_stock', 'updated_at'])
        usage_before = StockMovement.objects.filter(
            store=store, ingredient=ingredient, kind=StockMovement.Kind.USAGE,
        ).count()
        try:
            reserve_for_order(store, lines)
            raised = False
        except InventoryError as exc:
            raised = bool(str(exc))
        check('shortage raises InventoryError', raised)
        ingredient.refresh_from_db()
        check('failed reservation does not change stock',
              ingredient.current_stock == Decimal('1.00'),
              f'stock={ingredient.current_stock}')
        check('failed reservation writes no movement',
              StockMovement.objects.filter(
                  store=store, ingredient=ingredient, kind=StockMovement.Kind.USAGE,
              ).count() == usage_before)

        # ---------------------------------------------------------------- #
        # 5. Barcode field + waste aggregation wiring (Phase 6).
        # ---------------------------------------------------------------- #
        check('ingredient form exposes barcode', 'barcode' in IngredientForm().fields, '')
        check('movement form keeps manual kinds', 'waste' in StockMovementForm.MANUAL_KINDS, str(StockMovementForm.MANUAL_KINDS))
        inv_src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'apps', 'inventory', 'views_dashboard.py'), encoding='utf-8').read()
        check('report aggregates waste movements', 'StockMovement.Kind.WASTE' in inv_src and 'waste_total' in inv_src, '')
        check('movement prefill seeds ingredient + kind', "initial['ingredient']" in inv_src and 'initial[\'kind\']' in inv_src, '')

        barcode_ingredient = Ingredient.objects.create(
            store=store, name=f'آرد بارکد {uuid4().hex[:6]}', unit='گرم',
            barcode='BC' + uuid4().hex[:8], current_stock=Decimal('5.00'),
            min_stock=Decimal('1.00'), is_active=True,
        )
        check('barcode persisted on ingredient', bool(barcode_ingredient.barcode), str(barcode_ingredient.barcode))

        raise Rollback()


if __name__ == '__main__':
    try:
        main()
    except Rollback:
        pass
    passed = sum(results)
    print('')
    print(f'{passed}/{len(results)} checks passed. (All changes rolled back.)')
    sys.exit(0 if passed == len(results) else 1)
