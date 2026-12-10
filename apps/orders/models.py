"""Orders, payments and table reservations (PRD sections 10–12).

Money is stored in **Toman** (same unit as catalog prices and ZarinPal IRT).
Every order keeps a fixed snapshot of names, prices and options so later menu
changes never rewrite history.
"""
import uuid

from django.db import models
from django.utils import timezone


class StoreOrderSettings(models.Model):
    """Per-store switches for ordering, payment methods and reservations."""

    class GatewayMode(models.TextChoices):
        SANDBOX = 'sandbox', 'آزمایشی (Sandbox)'
        PRODUCTION = 'production', 'واقعی (Production)'

    store = models.OneToOneField(
        'tenants.Store', on_delete=models.CASCADE, related_name='order_settings',
        verbose_name='فروشگاه',
    )
    # Ordering channels
    table_ordering_enabled = models.BooleanField('سفارش روی میز', default=True)
    pickup_enabled = models.BooleanField('بیرون‌بر / تحویل حضوری', default=True)
    delivery_enabled = models.BooleanField('ارسال با پیک', default=True)
    # Payment methods — controlled by the store manager
    online_enabled = models.BooleanField('پرداخت آنلاین (زرینپال)', default=True)
    cod_enabled = models.BooleanField('پرداخت درب منزل', default=True)
    counter_enabled = models.BooleanField('پرداخت در محل (صندوق)', default=True)
    # Reservations
    reservation_enabled = models.BooleanField('رزرو میز', default=True)
    # Delivery pricing
    delivery_fee = models.DecimalField(
        'هزینه ارسال (تومان)', max_digits=12, decimal_places=0, default=0,
    )
    min_order_amount = models.DecimalField(
        'حداقل مبلغ سفارش (تومان)', max_digits=12, decimal_places=0, default=0,
    )
    # Optional per-store gateway credentials; blank = platform .env defaults
    merchant_id = models.CharField(
        'Merchant ID اختصاصی', max_length=100, blank=True,
        help_text='خالی بگذارید تا از تنظیمات سرور استفاده شود.',
    )
    gateway_mode = models.CharField(
        'حالت درگاه', max_length=10, choices=GatewayMode.choices, blank=True,
        help_text='خالی = همان حالت تنظیمات سرور.',
    )
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'تنظیمات سفارش فروشگاه'
        verbose_name_plural = 'تنظیمات سفارش فروشگاهها'

    def __str__(self):
        return f'تنظیمات سفارش {self.store.name}'

    @classmethod
    def get_for_store(cls, store):
        obj, _ = cls.objects.get_or_create(store=store)
        return obj

    def method_enabled(self, method: str) -> bool:
        return {
            Order.PaymentMethod.ONLINE: self.online_enabled,
            Order.PaymentMethod.COD: self.cod_enabled,
            Order.PaymentMethod.COUNTER: self.counter_enabled,
        }.get(method, False)

    def type_enabled(self, order_type: str) -> bool:
        return {
            Order.OrderType.TABLE: self.table_ordering_enabled,
            Order.OrderType.PICKUP: self.pickup_enabled,
            Order.OrderType.DELIVERY: self.delivery_enabled,
        }.get(order_type, False)


class Order(models.Model):
    class OrderType(models.TextChoices):
        TABLE = 'table', 'سفارش روی میز'
        PICKUP = 'pickup', 'بیرونبر / تحویل حضوری'
        DELIVERY = 'delivery', 'ارسال به آدرس'

    class Status(models.TextChoices):
        PENDING_PAYMENT = 'pending_payment', 'در انتظار پرداخت'
        AWAITING_ACCEPTANCE = 'awaiting_acceptance', 'در انتظار تأیید فروشگاه'
        ACCEPTED = 'accepted', 'پذیرفته شده'
        PREPARING = 'preparing', 'در حال آمادهسازی'
        READY = 'ready', 'آماده تحویل'
        COMPLETED = 'completed', 'تکمیل شده'
        REJECTED = 'rejected', 'رد شده'
        CANCELLED = 'cancelled', 'لغو شده'
        REFUNDED = 'refunded', 'بازپرداخت شده'

    class PaymentMethod(models.TextChoices):
        ONLINE = 'online', 'پرداخت آنلاین'
        COD = 'cod', 'پرداخت درب منزل'
        COUNTER = 'counter', 'پرداخت در محل'

    class PaymentStatus(models.TextChoices):
        UNPAID = 'unpaid', 'پرداخت نشده'
        PAID = 'paid', 'پرداخت شده'
        REFUNDED = 'refunded', 'بازپرداخت شده'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='orders',
        verbose_name='فروشگاه',
    )
    order_no = models.CharField('شماره سفارش', max_length=24)
    token = models.UUIDField('توکن پیگیری', default=uuid.uuid4, unique=True, editable=False)
    order_type = models.CharField('نوع سفارش', max_length=12, choices=OrderType.choices)
    table = models.ForeignKey(
        'tables.Table', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='orders', verbose_name='میز',
    )
    customer_name = models.CharField('نام مشتری', max_length=120)
    phone = models.CharField('موبایل', max_length=20)
    address = models.TextField('آدرس تحویل', blank=True)
    note = models.TextField('توضیحات مشتری', blank=True)

    items_amount = models.DecimalField('مبلغ اقلام (تومان)', max_digits=14, decimal_places=0, default=0)
    discount_amount = models.DecimalField('تخفیف (تومان)', max_digits=14, decimal_places=0, default=0)
    delivery_fee = models.DecimalField('هزینه ارسال (تومان)', max_digits=14, decimal_places=0, default=0)
    total_amount = models.DecimalField('مبلغ نهایی (تومان)', max_digits=14, decimal_places=0, default=0)

    payment_method = models.CharField('روش پرداخت', max_length=12, choices=PaymentMethod.choices)
    payment_status = models.CharField(
        'وضعیت پرداخت', max_length=12, choices=PaymentStatus.choices,
        default=PaymentStatus.UNPAID,
    )
    status = models.CharField(
        'وضعیت سفارش', max_length=24, choices=Status.choices,
        default=Status.PENDING_PAYMENT,
    )
    status_history = models.JSONField('تاریخچه وضعیت', default=list, blank=True)
    idempotency_key = models.CharField('کلید تکرارناپذیری', max_length=100, blank=True)
    coupon_code = models.CharField('کد کوپن', max_length=40, blank=True)
    stock_restored = models.BooleanField('موجودی برگردانده شد', default=False)

    created_at = models.DateTimeField('زمان ثبت', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)
    accepted_at = models.DateTimeField('زمان پذیرش', null=True, blank=True)
    prepared_at = models.DateTimeField('زمان آمادهسازی', null=True, blank=True)
    delivered_at = models.DateTimeField('زمان تحویل', null=True, blank=True)

    class Meta:
        verbose_name = 'سفارش'
        verbose_name_plural = 'سفارشها'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'order_no'], name='uniq_order_no_per_store',
            ),
            models.UniqueConstraint(
                fields=['store', 'idempotency_key'],
                name='uniq_order_idempotency_per_store',
            ),
        ]
        indexes = [models.Index(fields=['store', '-created_at'])]

    def __str__(self):
        return f'#{self.order_no} — {self.store.name}'

    @property
    def display_number(self):
        return f'#{self.order_no}'

    def append_history(self, new_status: str, note: str = ''):
        self.status_history.append({
            'status': new_status,
            'label': self.Status(new_status).label,
            'at': timezone.now().isoformat(),
            'note': note,
        })


class OrderItem(models.Model):
    """Immutable line snapshot — later product edits never change an order."""

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name='items', verbose_name='سفارش',
    )
    product = models.ForeignKey(
        'catalog.Product', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='order_items', verbose_name='محصول',
    )
    product_name = models.CharField('نام محصول در زمان سفارش', max_length=200)
    unit_price = models.DecimalField('قیمت واحد (تومان)', max_digits=12, decimal_places=0)
    quantity = models.PositiveIntegerField('تعداد')
    options = models.JSONField('تنوع و افزودنیها', default=list, blank=True)
    line_total = models.DecimalField('جمع خط (تومان)', max_digits=14, decimal_places=0)

    class Meta:
        verbose_name = 'قلم سفارش'
        verbose_name_plural = 'اقلام سفارش'

    def __str__(self):
        return f'{self.product_name} × {self.quantity}'


class OrderPayment(models.Model):
    """One payment attempt per order (authority + verified result)."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'در انتظار'
        VERIFIED = 'verified', 'تأیید شده'
        FAILED = 'failed', 'ناموفق'
        UNKNOWN = 'unknown', 'نیازمند بررسی'

    order = models.OneToOneField(
        Order, on_delete=models.CASCADE, related_name='payment', verbose_name='سفارش',
    )
    provider = models.CharField('درگاه', max_length=20, default='zarinpal')
    authority = models.CharField('Authority', max_length=100, blank=True)
    amount = models.DecimalField('مبلغ (تومان)', max_digits=14, decimal_places=0, default=0)
    status = models.CharField(
        'وضعیت', max_length=12, choices=Status.choices, default=Status.PENDING,
    )
    ref_id = models.CharField('شماره مرجع', max_length=50, blank=True)
    raw_response = models.JSONField('پاسخ درگاه', default=dict, blank=True)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    verified_at = models.DateTimeField('تاریخ تأیید', null=True, blank=True)

    class Meta:
        verbose_name = 'پرداخت سفارش'
        verbose_name_plural = 'پرداختهای سفارش'

    def __str__(self):
        return f'پرداخت {self.order.display_number} — {self.get_status_display()}'


class Reservation(models.Model):
    """Customer reservation request; staff confirms it manually in the panel."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'در انتظار تأیید'
        CONFIRMED = 'confirmed', 'تأیید شده'
        CANCELLED = 'cancelled', 'لغو شده'

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='reservations',
        verbose_name='فروشگاه',
    )
    table = models.ForeignKey(
        'tables.Table', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='reservations', verbose_name='میز دلخواه',
    )
    customer_name = models.CharField('نام مشتری', max_length=120)
    phone = models.CharField('موبایل', max_length=20)
    reserve_date = models.DateField('تاریخ رزرو')
    reserve_time = models.TimeField('ساعت رزرو')
    party_size = models.PositiveSmallIntegerField('تعداد نفرات', default=2)
    note = models.TextField('توضیحات', blank=True)
    status = models.CharField(
        'وضعیت', max_length=12, choices=Status.choices, default=Status.PENDING,
    )
    created_at = models.DateTimeField('زمان ثبت', auto_now_add=True)
    updated_at = models.DateTimeField('بهروزرسانی', auto_now=True)

    class Meta:
        verbose_name = 'رزرو میز'
        verbose_name_plural = 'رزروهای میز'
        ordering = ['reserve_date', 'reserve_time']
        indexes = [models.Index(fields=['store', 'status'])]

    def __str__(self):
        return f'{self.customer_name} — {self.reserve_date} {self.reserve_time}'


class CustomerAddress(models.Model):
    """A saved delivery address of a signed-in menu customer.

    Scoped per ``(store, phone)`` — the customer identity of the public menu
    is the verified phone number in the session, not a dashboard user. The
    checkout can then offer these addresses when the customer orders again.
    """

    store = models.ForeignKey(
        'tenants.Store', on_delete=models.CASCADE, related_name='customer_addresses',
        verbose_name='فروشگاه',
    )
    phone = models.CharField('موبایل', max_length=20)
    label = models.CharField('برچسب', max_length=60, default='آدرس')
    address = models.TextField('آدرس کامل')
    is_default = models.BooleanField('پیش‌فرض', default=False)
    created_at = models.DateTimeField('زمان ثبت', auto_now_add=True)

    class Meta:
        verbose_name = 'آدرس ذخیره‌شده'
        verbose_name_plural = 'آدرس‌های ذخیره‌شده'
        ordering = ['-is_default', '-created_at']
        indexes = [models.Index(fields=['store', 'phone'])]

    def __str__(self):
        return f'{self.label} — {self.address[:40]}'
