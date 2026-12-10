"""Audit logging helper — never raises, never blocks the business flow."""
import logging

logger = logging.getLogger('apps.audit')


def client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def log_action(*, action, request=None, store=None, actor=None,
               object_type='', object_id='', data=None):
    """Create an AuditLog entry. Failures are logged, not raised."""
    from .models import AuditLog

    if actor is None and request is not None:
        actor = getattr(request, 'user', None)
        if actor is not None and not actor.is_authenticated:
            actor = None
    if store is None and request is not None:
        store = getattr(request, 'panel_store', None) or getattr(request, 'tenant', None)
    try:
        AuditLog.objects.create(
            store=store,
            actor=actor,
            action=action,
            object_type=object_type,
            object_id=str(object_id or ''),
            ip=client_ip(request),
            data=data or {},
        )
    except Exception:  # pragma: no cover - auditing must never break a request
        logger.exception('Failed to write audit log for action=%s', action)
