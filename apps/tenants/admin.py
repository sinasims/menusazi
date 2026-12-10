from django.contrib import admin

from .models import Store, StoreDomain, StoreMembership


class MembershipInline(admin.TabularInline):
    model = StoreMembership
    extra = 0


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'business_type', 'city', 'status', 'is_featured', 'created_at')
    list_filter = ('status', 'business_type', 'city')
    search_fields = ('name', 'slug', 'phone')
    prepopulated_fields = {'slug': ('name',)}
    inlines = [MembershipInline]
    actions = ['make_featured', 'remove_featured']

    @admin.action(description='نمایش در لندینگ')
    def make_featured(self, request, queryset):
        queryset.update(is_featured=True)

    @admin.action(description='حذف از لندینگ')
    def remove_featured(self, request, queryset):
        queryset.update(is_featured=False)


@admin.register(StoreDomain)
class StoreDomainAdmin(admin.ModelAdmin):
    list_display = ('domain', 'store', 'verified_at', 'is_primary', 'created_at')
    search_fields = ('domain', 'store__name')
    readonly_fields = ('verification_token',)


@admin.register(StoreMembership)
class StoreMembershipAdmin(admin.ModelAdmin):
    list_display = ('user', 'store', 'role', 'status', 'joined_at')
    list_filter = ('role', 'status')
    search_fields = ('user__phone', 'store__name')
