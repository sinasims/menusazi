"""Recover subscription payments whose gateway callback was lost (PRD 12.4)."""
import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from .models import PaymentAttempt
from .services import verify_and_activate

logger = logging.getLogger('apps.subscriptions.tasks')


@shared_task(
    name='subscriptions.recheck_unknown_attempts',
    bind=True, autoretry_for=(Exception,), retry_backoff=60,
    retry_jitter=True, max_retries=3,
)
def recheck_unknown_attempts(self, older_than_minutes=2, limit=50):
    """Re-verify saved authorities for started/unknown subscription attempts."""
    cutoff = timezone.now() - timedelta(minutes=older_than_minutes)
    attempts = PaymentAttempt.objects.filter(
        status__in=[
            PaymentAttempt.Status.PENDING,
            PaymentAttempt.Status.STARTED,
            PaymentAttempt.Status.UNKNOWN,
        ],
        created_at__lt=cutoff,
    ).exclude(authority='')[:limit]
    recovered = 0
    for attempt in attempts:
        try:
            result = verify_and_activate(attempt.authority, 'OK')
            if result.get('ok'):
                recovered += 1
        except Exception:
            logger.exception('Subscription recheck failed for attempt %s', attempt.pk)
    return {'checked': len(attempts), 'recovered': recovered}
