from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.core'
    label = 'core'
    verbose_name = 'هسته'

    def ready(self):
        # Connect file auto-delete signals (no-op if already imported).
        from . import files  # noqa: F401
