"""Customer loyalty profiles, points ledger and campaigns (PRD 19).

Money is stored in Toman. Points are never edited directly: every mutation
goes through :mod:`apps.loyalty.services` and is recorded as a
:class:`LoyaltyEntry`, so the profile balance is always backed by a ledger.
"""
from django.conf import settings
from django.db import models


class CustomerProfile(models.Model):
    """One customer (phone number) per store, with denormalised stats."""

    class Tier(models.TextChoices):
        BRONZE = 'bronze', 'برنزی'
        SILVER = 'silver', 'نقرهای'
        GOLD = 'gold', 'طلایی'
        PLATINUM = 'platinum', 'پلاتینیوم'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE,
        related_name='loyalty_profiles', verbose_name='فروشگاه',
    )
    phone = models.CharField('موبایل', max_length=20)
    name = models.CharField('نام مشتری', max_length=120, blank=True)
    marketing_opt_in = models.BooleanField('رضایت پیامک تبلیغاتی', default=False)
    birthday = models.DateField('تاریخ تولد', null=True, blank=True)
    joined_at = models.DateTimeField('تاریخ عضویت', auto_now_add=True)
    last_order_at = models.DateTimeField('آخرین سفارش', null=True, blank=True)
    orders_count = models.PositiveIntegerField('تعداد سفارش', default=0)
    total_spent = models.DecimalField(
        'مجموع خرید (تومان)', max_digits=14, decimal_places=0, default=0,
    )
    points = models.PositiveIntegerField('امتیاز فعلی', default=0)
    tier = models.CharField(
        'سطح مشتری', max_length=10, choices=Tier.choices, default=Tier.BRONZE,
    )

    class Meta:
        verbose_name = 'پروفایل مشتری'
        verbose_name_plural = 'پروفایل مشتریها'
        ordering = ['-points', '-joined_at']
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'phone'], name='uniq_loyalty_profile_store_phone',
            ),
        ]
        indexes = [models.Index(fields=['store', '-points'])]

    def __str__(self):
        return f'{self.name or self.phone} — {self.store.name}'

    @property
    def display_name(self):
        return self.name or self.phone


class LoyaltyEntry(models.Model):
    """Append-only points ledger — one row for every point mutation."""

    class Kind(models.TextChoices):
        EARN = 'earn', 'کسب امتیاز'
        SPEND = 'spend', 'استفاده از امتیاز'
        ADJUST = 'adjust', 'تعدیل دستی'
        EXPIRE = 'expire', 'انقضای امتیاز'
        REVOKE = 'revoke', 'بازگردان امتیاز'

    profile = models.ForeignKey(
        CustomerProfile, on_delete=models.CASCADE,
        related_name='entries', verbose_name='پروفایل مشتری',
    )
    order = models.ForeignKey(
        'orders.Order', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='loyalty_entries', verbose_name='سفارش',
    )
    kind = models.CharField('نوع تغییر', max_length=8, choices=Kind.choices)
    points = models.IntegerField('امتیاز (مثبت یا منفی)')
    note = models.TextField('توضیح', blank=True)
    created_at = models.DateTimeField('زمان ثبت', auto_now_add=True)

    class Meta:
        verbose_name = 'رکورد امتیاز'
        verbose_name_plural = 'دفترکل امتیازها'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['order', 'kind'], name='uniq_loyalty_entry_order_kind',
            ),
        ]
        indexes = [
            models.Index(fields=['profile', '-created_at']),
            models.Index(fields=['kind', '-created_at']),
        ]

    def __str__(self):
        return f'{self.get_kind_display()} {self.points:+d} — {self.profile}'


class Campaign(models.Model):
    """A store-scoped outreach campaign with an SMS spend cap."""

    class Status(models.TextChoices):
        DRAFT = 'draft', 'پیشنویس'
        SENT = 'sent', 'ارسالشده'
        CANCELLED = 'cancelled', 'لغوشده'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE,
        related_name='loyalty_campaigns', verbose_name='فروشگاه',
    )
    name = models.CharField('نام کمپین', max_length=120)
    message = models.TextField('متن پیام')
    coupon_code = models.CharField('کد کوپن', max_length=40, blank=True)
    inactive_days = models.PositiveIntegerField(
        'حداقل روزهای عدم مراجعه', null=True, blank=True,
        help_text='فقط مشتریانی که حداقل این مدت سفارش نداشتهاند دریافت میکنند.',
    )
    starts_at = models.DateTimeField('شروع کمپین', null=True, blank=True)
    ends_at = models.DateTimeField('پایان کمپین', null=True, blank=True)
    budget_sms = models.PositiveIntegerField('سقف پیامک', default=0)
    sent_count = models.PositiveIntegerField('تعداد ارسالشده', default=0)
    status = models.CharField(
        'وضعیت', max_length=10, choices=Status.choices, default=Status.DRAFT,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='loyalty_campaigns', verbose_name='ایجادکننده',
    )
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'کمپین'
        verbose_name_plural = 'کمپینها'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'name'], name='uniq_loyalty_campaign_store_name',
            ),
        ]
        indexes = [
            models.Index(fields=['store', '-created_at']),
            models.Index(fields=['store', 'status']),
        ]

    def __str__(self):
        return f'{self.name} — {self.store.name}'

    @property
    def remaining_sms(self):
        return max(0, self.budget_sms - self.sent_count)
