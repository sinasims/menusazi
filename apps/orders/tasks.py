"""Background recovery of online order payments (PRD 12.4 / 12.5).

The gateway callback is only a hint: a customer may pay successfully and then
lose connectivity before returning to our site. Since the authority is stored
on ``OrderPayment``, we can ask ZarinPal again later. Verification is
idempotent, so repeating it never charges or confirms twice.
"""
import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from .models import Order, OrderPayment
from .services import set_order_status, verify_online_payment

logger = logging.getLogger('apps.orders.tasks')


@shared_task(
    name='orders.recheck_stale_payments',
    bind=True, autoretry_for=(Exception,), retry_backoff=60,
    retry_jitter=True, max_retries=3,
)
def recheck_stale_payments(self, older_than_minutes=2, limit=50):
    """Ask the gateway again about authorities whose callback never arrived."""
    cutoff = timezone.now() - timedelta(minutes=older_than_minutes)
    payments = OrderPayment.objects.filter(
        status__in=[OrderPayment.Status.PENDING, OrderPayment.Status.UNKNOWN],
        created_at__lt=cutoff,
    ).exclude(authority='').select_related('order')[:limit]
    recovered = 0
    for payment in payments:
        try:
            if verify_online_payment(payment.order, payment.authority):
                recovered += 1
        except Exception:
            logger.exception('Payment recheck failed for order %s', payment.order_id)
    return {'checked': len(payments), 'recovered': recovered}


@shared_task(
    name='orders.release_expired_unpaid_orders',
    bind=True, autoretry_for=(Exception,), retry_backoff=60,
    retry_jitter=True, max_retries=3,
)
def release_expired_unpaid_orders(self, older_than_minutes=10, limit=50):
    """Cancel truly unpaid orders — never on an uncertain gateway answer."""
    cutoff = timezone.now() - timedelta(minutes=older_than_minutes)
    orders = Order.objects.filter(
        payment_method=Order.PaymentMethod.ONLINE,
        payment_status=Order.PaymentStatus.UNPAID,
        status=Order.Status.PENDING_PAYMENT,
        created_at__lt=cutoff,
    ).select_related('payment')[:limit]
    released = 0
    for order in orders:
        payment = getattr(order, 'payment', None)
        authority = payment.authority if payment else ''
        if authority and payment.status in (
            OrderPayment.Status.PENDING, OrderPayment.Status.UNKNOWN,
        ):
            try:
                verify_online_payment(order, authority)
            except Exception:
                logger.exception('Pre-release verify failed for order %s', order.pk)
                continue
            order.refresh_from_db()
            payment.refresh_from_db()
            if (
                order.payment_status == Order.PaymentStatus.PAID
                or payment.status != OrderPayment.Status.FAILED
            ):
                # Paid or still uncertain → keep the reservation.
                continue
        try:
            set_order_status(
                order, Order.Status.CANCELLED,
                note='مهلت ۱۰ دقیقهای پرداخت آنلاین به پایان رسید',
            )
        except Exception:
            logger.exception('Could not release expired order %s', order.pk)
            continue
        released += 1
    return {'checked': len(orders), 'released': released}
