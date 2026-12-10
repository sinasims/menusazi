from django.contrib import admin

from .models import Table


@admin.register(Table)
class TableAdmin(admin.ModelAdmin):
    list_display = ('name', 'store', 'capacity', 'status', 'sort', 'updated_at')
    list_filter = ('status',)
    search_fields = ('name', 'store__slug')
