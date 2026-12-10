import re

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone

PERSIAN_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789')


def normalize_phone(raw: str) -> str:
    """Normalize a phone number to ``09xxxxxxxxx`` (Latin digits)."""
    phone = (raw or '').strip().translate(PERSIAN_DIGITS)
    phone = phone.replace(' ', '').replace('-', '').replace('+98', '0')
    if phone.startswith('98') and len(phone) == 12:
        phone = '0' + phone[2:]
    return phone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, phone, password=None, **extra):
        if not phone:
            raise ValueError('شماره موبایل الزامی است.')
        phone = normalize_phone(phone)
        if not re.match(r'^09\d{9}$', phone):
            raise ValueError('شماره موبایل نامعتبر است (مثال: 09121234567).')
        user = self.model(phone=phone, **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, phone, password=None, **extra):
        extra.setdefault('is_staff', False)
        extra.setdefault('is_superuser', False)
        return self._create_user(phone, password, **extra)

    def create_superuser(self, phone, password=None, **extra):
        extra.setdefault('is_staff', True)
        extra.setdefault('is_superuser', True)
        extra.setdefault('is_active', True)
        if extra.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')
        return self._create_user(phone, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Platform-wide account — membership in stores is a separate concept."""

    phone = models.CharField('شماره موبایل', max_length=11, unique=True)
    first_name = models.CharField('نام', max_length=60, blank=True)
    last_name = models.CharField('نام خانوادگی', max_length=60, blank=True)
    is_active = models.BooleanField('فعال', default=True)
    is_staff = models.BooleanField('دسترسی مدیریت سامانه', default=False)
    is_superuser = models.BooleanField('مدیر اصلی', default=False)
    date_joined = models.DateTimeField('تاریخ عضویت', default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = []

    class Meta:
        verbose_name = 'کاربر'
        verbose_name_plural = 'کاربران'
        ordering = ['-date_joined']

    def __str__(self):
        return self.full_name or self.phone

    @property
    def full_name(self):
        return f'{self.first_name} {self.last_name}'.strip()

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.first_name or self.phone


class OTPChallenge(models.Model):
    """One-time login code — stored hashed, with expiry and attempt limits."""

    class Purpose(models.TextChoices):
        LOGIN = 'login', 'ورود'
        REDEEM = 'redeem', 'استفاده از امتیاز'
        REGISTER = 'register', 'ثبت‌نام'
        # Menu customer sign-in (apps.publicmenu.account_views) — same OTP
        # machinery, isolated from the staff login so codes never cross over.
        CUSTOMER = 'customer', 'ورود مشتری'

    phone = models.CharField('شماره موبایل', max_length=11, db_index=True)
    purpose = models.CharField('هدف', max_length=20, choices=Purpose.choices, default=Purpose.LOGIN)
    code_hash = models.CharField('هش کد', max_length=128)
    salt = models.CharField('نمک هش', max_length=64)
    created_at = models.DateTimeField('تاریخ ایجاد', auto_now_add=True)
    expires_at = models.DateTimeField('تاریخ انقضا')
    consumed_at = models.DateTimeField('تاریخ مصرف', null=True, blank=True)
    attempts = models.PositiveSmallIntegerField('تعداد تلاش', default=0)
    ip = models.GenericIPAddressField('IP درخواست‌دهنده', null=True, blank=True)

    class Meta:
        verbose_name = 'چالش کد یک‌بارمصرف'
        verbose_name_plural = 'چالش‌های کد یک‌بارمصرف'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['phone', 'purpose', '-created_at']),
            models.Index(fields=['expires_at']),
        ]

    def __str__(self):
        return f'OTP {self.phone} ({self.purpose})'

    @property
    def is_valid(self):
        now = timezone.now()
        return (
            self.consumed_at is None
            and self.expires_at > now
            and self.attempts < 5
        )
