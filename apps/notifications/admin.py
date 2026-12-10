from django.contrib import admin

from .models import NotificationLog


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'store', 'channel', 'status', 'recipient', 'order', 'event')
    list_filter = ('channel', 'status', 'event')
    search_fields = ('store__name', 'store__slug', 'recipient', 'order__order_no')
    readonly_fields = [f.name for f in NotificationLog._meta.fields]

    def has_add_permission(self, request):
        return False
