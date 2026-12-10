"""Subscription plans, subscriptions, invoices and payment attempts.

All amounts are in **Toman** (PRD rule: one explicit currency unit).
"""
import uuid

from django.db import models
from django.db.models import F
from django.utils import timezone


class SubscriptionPlan(models.Model):
    """Admin-configurable plan — limits live in JSON, never hardcoded (PRD 6.2)."""

    name = models.CharField('نام پلن', max_length=80)
    slug = models.SlugField('نامک', max_length=40, unique=True)
    description = models.TextField('توضیحات', blank=True)
    price = models.DecimalField(
        'قیمت (تومان)', max_digits=12, decimal_places=0,
        help_text='قیمت برای کل مدت پلن؛ پلن آزمایشی صفر است.',
    )
    duration_days = models.PositiveIntegerField('مدت (روز)')
    is_trial = models.BooleanField('پلن آزمایشی', default=False)
    is_active = models.BooleanField('فعال', default=True)
    sort = models.PositiveSmallIntegerField('ترتیب نمایش', default=0)
    features = models.JSONField(
        'مزایا', default=list, blank=True,
        help_text='لیست متن‌هایی که در صفحه تعرفه نمایش داده می‌شود.',
    )
    limits = models.JSONField(
        'محدودیت‌ها', default=dict, blank=True,
        help_text='مثلاً {"products": 30, "staff": 2, "custom_domain": false, "sms_quota": 50}',
    )
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)

    class Meta:
        verbose_name = 'پلن اشتراک'
        verbose_name_plural = 'پلن‌های اشتراک'
        ordering = ['sort', 'price']

    def __str__(self):
        return f'{self.name} ({self.get_price_display()})'

    def get_price_display(self):
        from apps.core.utils import fa_money

        return fa_money(self.price)

    @property
    def limit_map(self):
        return self.limits or {}


class Subscription(models.Model):
    class Status(models.TextChoices):
        TRIAL = 'trial', 'آزمایشی'
        ACTIVE = 'active', 'فعال'
        PAST_DUE = 'past_due', 'پرداخت‌نشده'
        SUSPENDED = 'suspended', 'معلق'
        EXPIRED = 'expired', 'منقضی'
        CANCELLED = 'cancelled', 'لغوشده'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='subscriptions',
        verbose_name='فروشگاه',
    )
    plan = models.ForeignKey(
        SubscriptionPlan, on_delete=models.PROTECT, related_name='subscriptions',
        verbose_name='پلن',
    )
    status = models.CharField('وضعیت', max_length=12, choices=Status.choices, default=Status.TRIAL)
    started_at = models.DateTimeField('شروع')
    expires_at = models.DateTimeField('پایان')
    auto_renew = models.BooleanField('تمدید خودکار', default=False)
    cancelled_at = models.DateTimeField('تاریخ لغو', null=True, blank=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    # SMS.ir is paid by the platform, so each subscription carries its own
    # credit. The granted amount is snapshotted at purchase time: later edits
    # to the plan's limits must not change what a store already paid for.
    sms_quota_granted = models.PositiveIntegerField(
        'سهمیه پیامک', default=0,
        help_text='تعداد پیامکهایی که در این اشتراک به فروشگاه تعلق میگیرد.',
    )
    sms_quota_used = models.PositiveIntegerField('پیامک مصرفشده', default=0)

    class Meta:
        verbose_name = 'اشتراک'
        verbose_name_plural = 'اشتراک‌ها'
        ordering = ['-expires_at']

    def __str__(self):
        return f'{self.store} — {self.plan} ({self.status})'

    @property
    def is_current(self):
        return (
            self.status in (self.Status.TRIAL, self.Status.ACTIVE)
            and self.expires_at > timezone.now()
        )

    @property
    def sms_quota_total(self):
        """Entitlement for this subscription (falls back to the plan on old rows)."""
        if self.sms_quota_granted:
            return int(self.sms_quota_granted)
        return int((self.plan.limit_map or {}).get('sms_quota') or 0)

    @property
    def sms_quota_remaining(self):
        return max(0, self.sms_quota_total - int(self.sms_quota_used or 0))

    def reserve_sms_quota(self):
        """Atomically claim one credit. False means the quota is exhausted."""
        updated = Subscription.objects.filter(
            pk=self.pk, sms_quota_used__lt=self.sms_quota_total,
        ).update(sms_quota_used=F('sms_quota_used') + 1)
        return updated > 0

    def refund_sms_quota(self):
        """Give a credit back when the provider rejected the message."""
        Subscription.objects.filter(pk=self.pk, sms_quota_used__gt=0).update(
            sms_quota_used=F('sms_quota_used') - 1,
        )


class SubscriptionInvoice(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'در انتظار پرداخت'
        PAID = 'paid', 'پرداخت‌شده'
        FAILED = 'failed', 'ناموفق'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='invoices',
        verbose_name='فروشگاه',
    )
    plan = models.ForeignKey(
        SubscriptionPlan, on_delete=models.PROTECT, related_name='invoices',
        verbose_name='پلن',
    )
    subscription = models.ForeignKey(
        Subscription, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='invoices', verbose_name='اشتراک',
    )
    amount = models.DecimalField('مبلغ (تومان)', max_digits=12, decimal_places=0)
    status = models.CharField('وضعیت', max_length=10, choices=Status.choices, default=Status.PENDING)
    ref_id = models.CharField('شماره تراکنش', max_length=64, blank=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    paid_at = models.DateTimeField('تاریخ پرداخت', null=True, blank=True)

    class Meta:
        verbose_name = 'صورتحساب اشتراک'
        verbose_name_plural = 'صورتحساب‌های اشتراک'
        ordering = ['-created_at']

    def __str__(self):
        return f'INV-{self.pk:06d} ({self.get_status_display()})'

    @property
    def number(self):
        return f'INV-{self.pk:06d}'


class PaymentAttempt(models.Model):
    """Every attempt is recorded independently (PRD 12.4)."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'در انتظار'
        STARTED = 'started', 'هدایت به درگاه'
        SUCCESS = 'success', 'موفق'
        FAILED = 'failed', 'ناموفق'
        UNKNOWN = 'unknown', 'نیازمند بررسی'

    public_id = models.UUIDField('شناسه عمومی', default=uuid.uuid4, editable=False, unique=True)
    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='payment_attempts',
        verbose_name='فروشگاه',
    )
    invoice = models.ForeignKey(
        SubscriptionInvoice, on_delete=models.CASCADE, related_name='attempts',
        verbose_name='صورتحساب',
    )
    amount = models.DecimalField('مبلغ (تومان)', max_digits=12, decimal_places=0)
    description = models.CharField('توضیح', max_length=255, blank=True)
    authority = models.CharField(
        'Authority زرین‌پال', max_length=64, unique=True, null=True, blank=True
    )
    ref_id = models.CharField('شماره تراکنش', max_length=64, blank=True)
    status = models.CharField('وضعیت', max_length=10, choices=Status.choices, default=Status.PENDING)
    gateway_response = models.JSONField('پاسخ درگاه', default=dict, blank=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    started_at = models.DateTimeField('شروع', null=True, blank=True)
    verified_at = models.DateTimeField('زمان تأیید', null=True, blank=True)
    updated_at = models.DateTimeField('به‌روزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'تلاش پرداخت'
        verbose_name_plural = 'تلاش‌های پرداخت'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', '-created_at'])]

    def __str__(self):
        return f'{self.public_id} — {self.amount} ({self.status})'
