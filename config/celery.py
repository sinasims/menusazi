"""Celery application.

Background worker, beat and Redis run locally via ``scripts/restart_services.ps1``.
Set ``CELERY_TASK_ALWAYS_EAGER=False`` so notifications, payment recovery and
the nightly encrypted backup are dispatched through the broker.
"""
import os

from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

app = Celery('cafe_yar')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()
