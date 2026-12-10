from django.contrib import admin

from .models import PaymentAttempt, Subscription, SubscriptionInvoice, SubscriptionPlan


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'price', 'duration_days', 'is_trial', 'is_active', 'sort')
    list_filter = ('is_active', 'is_trial')
    prepopulated_fields = {'slug': ('name',)}


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        'store', 'plan', 'status', 'started_at', 'expires_at',
        'sms_quota_remaining', 'sms_quota_total', 'auto_renew',
    )
    list_filter = ('status', 'plan')
    search_fields = ('store__name', 'store__slug')
    readonly_fields = ('created_at',)


@admin.register(SubscriptionInvoice)
class SubscriptionInvoiceAdmin(admin.ModelAdmin):
    list_display = ('number', 'store', 'plan', 'amount', 'status', 'ref_id', 'created_at', 'paid_at')
    list_filter = ('status', 'plan')
    search_fields = ('store__name', 'ref_id')
    readonly_fields = ('created_at', 'paid_at')


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(admin.ModelAdmin):
    list_display = ('public_id', 'store', 'amount', 'status', 'authority', 'ref_id', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('authority', 'ref_id', 'store__name')
    readonly_fields = [f.name for f in PaymentAttempt._meta.fields]

    def has_add_permission(self, request):
        return False
