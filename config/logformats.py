"""Log formatters used by ``config.settings.base`` (plain vs. shipper-ready)."""
import json
import logging
import time


class JsonFormatter(logging.Formatter):
    """One JSON object per line — easy for Loki/CloudWatch/ELK to ingest."""

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        payload = {
            'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z', time.localtime(record.created)),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
        }
        if record.exc_info:
            payload['exception'] = self.formatException(record.exc_info)
        request = getattr(record, 'request', None)
        if request is not None:  # populated by django.request when available
            payload['path'] = getattr(request, 'path', '')
            payload['method'] = getattr(request, 'method', '')
        return json.dumps(payload, ensure_ascii=False)
