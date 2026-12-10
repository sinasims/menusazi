"""Analytics + offline assistant checks (rolled back, ORM only).

Mirrors scripts/core_hardening_test.py: one atomic block, no HTTP calls, no
payments, no network. Everything created here is discarded by ``Rollback``.
"""
import os
import sys
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.analytics.services import daily_sales, status_breakdown, top_products  # noqa: E402
from apps.assistant.models import AssistantUsage  # noqa: E402
from apps.assistant.services import (  # noqa: E402
    CHANGE_REQUEST_MESSAGE,
    AssistantLimitExceeded,
    record_usage,
    suggest_for_customer,
    suggest_for_manager,
)
from apps.catalog.models import Product  # noqa: E402
from apps.orders.models import Order, OrderItem  # noqa: E402
from apps.tenants.models import Store  # noqa: E402

results = []


def check(label, condition, detail=''):
    ok = bool(condition)
    results.append(ok)
    print(f'{"OK " if ok else "FAIL"} {label:52} {detail}')


class Rollback(Exception):
    pass


def make_order(store, product, phone, quantity):
    """Create a paid/completed order directly through the ORM."""
    amount = int(product.price) * quantity
    order = Order.objects.create(
        store=store,
        order_no=f'AN{uuid4().hex[:20]}',
        idempotency_key=f'an-{uuid4().hex}',
        order_type=Order.OrderType.PICKUP,
        customer_name='تست تحلیل',
        phone=phone,
        items_amount=amount,
        total_amount=amount,
        payment_method=Order.PaymentMethod.COD,
        payment_status=Order.PaymentStatus.PAID,
        status=Order.Status.COMPLETED,
    )
    OrderItem.objects.create(
        order=order,
        product=product,
        product_name=product.name,
        unit_price=product.price,
        quantity=quantity,
        line_total=amount,
    )
    return order, amount


def main():
    with transaction.atomic():
        store = Store.objects.get(slug='cafe')
        product = (
            store.products.filter(is_published=True)
            .exclude(stock=0)
            .order_by('sort', 'name')
            .first()
        )
        if product is None:
            raise RuntimeError('No published product for store slug "cafe".')
        phone = '09129' + f'{uuid4().int % 1000000:06d}'
        order, amount = make_order(store, product, phone, 2)
        make_order(store, product, phone, 1)  # repeat customer

        # ---------------------------------------------------------------- #
        # 1. Analytics services see the ORM-created paid/completed order.
        # ---------------------------------------------------------------- #
        today = timezone.localdate().isoformat()
        row = next((item for item in daily_sales(store, 7) if item['date'] == today), None)
        # The two orders created here are qty 2 + qty 1, i.e. 1.5 * amount.
        # Assert only against them so the check holds on a fresh day with no
        # other orders yet (the suite runs this script first alphabetically).
        check(
            'daily_sales counts paid completed orders',
            bool(row and row['orders'] >= 2 and row['paid'] >= 2
                 and row['total'] >= amount * 3 // 2),
            str(row),
        )
        top = top_products(store, 10)
        line = next((item for item in top if item['name'] == product.name), None)
        check('top_products includes ordered product', bool(line and line['qty'] >= 3), str(line))
        statuses = {item['status']: item['count'] for item in status_breakdown(store)}
        check('status_breakdown counts completed', statuses.get(Order.Status.COMPLETED, 0) >= 2,
              str(statuses.get(Order.Status.COMPLETED)))

        # ---------------------------------------------------------------- #
        # 2. Customer assistant uses the real catalog name and price.
        # ---------------------------------------------------------------- #
        expected_price = int(
            product.sale_price
            if product.sale_price is not None and product.sale_price > 0
            else product.price
        )
        answer = suggest_for_customer(store, f'قیمت {product.name} چقدر است؟')
        check(
            'customer answer has real name and price',
            product.name in answer['answer']
            and str(expected_price) in answer['answer']
            and bool(answer['products']),
            answer['answer'].splitlines()[1] if len(answer['answer'].splitlines()) > 1 else '',
        )

        # ---------------------------------------------------------------- #
        # 3. Manager insights are readable, deterministic and non-empty.
        # ---------------------------------------------------------------- #
        # Fresh user keeps the quota check independent of any panel browsing.
        insight_user = User.objects.create(phone=f'0914{uuid4().int % 10000000:07d}')
        insights = suggest_for_manager(store, insight_user)
        check('manager insights non-empty', bool(insights), f'{len(insights)} insights')
        check(
            'insights have kind/title/body',
            all({'kind', 'title', 'body'} <= set(item) for item in insights),
        )

        # ---------------------------------------------------------------- #
        # 4. Change requests are always refused with the fixed message.
        # ---------------------------------------------------------------- #
        for request in ('تغییر قیمت این محصول', 'delete product', 'حذف محصول'):
            refused = suggest_for_customer(store, request)
            check(
                f'refuses change request: {request}',
                refused['answer'] == CHANGE_REQUEST_MESSAGE and refused['products'] == [],
            )

        # ---------------------------------------------------------------- #
        # 5. Daily cap is enforced (override via the module constant).
        # ---------------------------------------------------------------- #
        cap_user = User.objects.create(phone=f'0913{uuid4().int % 10000000:07d}')
        with patch('apps.assistant.services.DAILY_LIMIT', 1):
            record_usage(store, cap_user, AssistantUsage.Scope.CUSTOMER, 'اولی')
            before = AssistantUsage.objects.filter(store=store, user=cap_user).count()
            exceeded = False
            try:
                record_usage(store, cap_user, AssistantUsage.Scope.CUSTOMER, 'دومی')
            except AssistantLimitExceeded as exc:
                exceeded = 'سقف' in str(exc)
            after = AssistantUsage.objects.filter(store=store, user=cap_user).count()
            check('daily usage cap enforced', before == 1 and after == 1 and exceeded,
                  f'{before} -> {after}')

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
