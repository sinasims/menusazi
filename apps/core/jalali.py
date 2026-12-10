"""Jalali (Persian calendar) conversion at the UI boundary.

The database and API payloads stay Gregorian ISO. These helpers only turn what
the user types or sees into/from the Jalali calendar.
"""
import datetime as dt
import re

import jdatetime
from django.utils import timezone

from .utils import fa_digits

_PERSIAN_TO_LATIN = str.maketrans(
    '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789',
)
_DATE_RE = re.compile(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$')
_TIME_RE = re.compile(r'^(\d{1,2}):(\d{2})$')


def latin_digits(value):
    """Normalise Persian/Arabic-Indic digits to Latin digits."""
    return str(value or '').translate(_PERSIAN_TO_LATIN)


def parse_jalali_date(value):
    """Return a Gregorian ``date`` for a Jalali ``YYYY/MM/DD`` input.

    Gregorian ISO strings (year >= 1500) keep working for existing API
    clients. Invalid values return ``None`` so callers can show a Persian
    validation error.
    """
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    match = _DATE_RE.match(latin_digits(value).strip())
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    if year >= 1500:
        try:
            return dt.date(year, month, day)
        except ValueError:
            return None
    try:
        return jdatetime.date(year, month, day).togregorian()
    except ValueError:
        return None


def parse_jalali_time(value):
    match = _TIME_RE.match(latin_digits(value).strip())
    if not match:
        return None
    hour, minute = (int(part) for part in match.groups())
    if hour > 23 or minute > 59:
        return None
    return dt.time(hour, minute)


def combine_jalali(date_value, time_value=None):
    """Build a naive Gregorian datetime from a Jalali date and a clock time."""
    day = parse_jalali_date(date_value)
    if day is None:
        return None
    clock = parse_jalali_time(time_value) if time_value else dt.time.min
    if clock is None:
        clock = dt.time.min
    return dt.datetime.combine(day, clock)


def _coerce_gregorian(value):
    if value in (None, ''):
        return None
    if isinstance(value, str):
        raw = value.strip()
        if 'T' in raw or (' ' in raw and ':' in raw):
            try:
                from django.utils.dateparse import parse_datetime
                parsed = parse_datetime(raw)
            except Exception:
                parsed = None
            if parsed is not None:
                value = parsed
            else:
                value = parse_jalali_date(raw.split('T', 1)[0].split(' ', 1)[0])
        else:
            value = parse_jalali_date(raw)
    if isinstance(value, dt.datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        return value
    return value if isinstance(value, dt.date) else None


def format_jalali(value, fmt='%Y/%m/%d'):
    """Render a date/datetime/ISO string with Persian digits in Jalali."""
    value = _coerce_gregorian(value)
    if value is None:
        return ''
    if isinstance(value, dt.datetime):
        jdt = jdatetime.datetime.fromgregorian(datetime=value)
        return fa_digits(jdt.strftime(fmt))
    return fa_digits(jdatetime.date.fromgregorian(date=value).strftime(fmt))


def jalali_day(value):
    """Day of the Jalali month — used by the analytics chart labels."""
    value = _coerce_gregorian(value)
    if value is None:
        return ''
    return jdatetime.date.fromgregorian(date=value).day
