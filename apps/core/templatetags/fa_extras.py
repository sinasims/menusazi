from django import template

from ..jalali import format_jalali
from ..utils import fa_digits, fa_int, fa_money

register = template.Library()


@register.filter
def get_item(mapping, key):
    """Safe dictionary lookup in templates (returns '' for missing keys)."""
    if isinstance(mapping, dict):
        return mapping.get(key, '')
    return ''


@register.filter
def fa_num(value):
    """Latin digits -> Persian digits."""
    return fa_digits(value)


@register.filter(name='fa_int')
def fa_int_filter(value):
    """``1234000`` -> ``۱٬۲۳۴٬۰۰۰``."""
    try:
        return fa_int(value)
    except (TypeError, ValueError):
        return fa_digits(value)


@register.filter(name='fa_money')
def fa_money_filter(value):
    """``1234000`` -> ``۱٬۲۳۴٬۰۰۰ تومان``."""
    try:
        return fa_money(value)
    except (TypeError, ValueError):
        return ''


@register.filter
def jalali(value, fmt='%Y/%m/%d'):
    """Convert a date/datetime/ISO string to Jalali with Persian digits."""
    return format_jalali(value, fmt)


@register.filter
def jalali_time(value):
    """Return only the Jalali/local time portion with Persian digits."""
    return jalali(value, '%H:%M')


@register.filter
def grouped_hours(value):
    """Merge consecutive days with identical hours into a single display row.

    The input is a Store.working_hours dict. Output is a list of dicts with
    ``label`` (e.g. «شنبه تا چهارشنبه»), ``open``, ``close`` and ``closed``.
    Non-consecutive days are never merged, and closed days group together
    regardless of their stored open/close values.
    """
    week = ('شنبه', 'یکشنبه', 'دوشنبه', 'سه\u200cشنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه')
    source = value if isinstance(value, dict) else {}
    days = [day for day in week if day in source]
    days += [day for day in source if day not in days]

    groups = []
    for day in days:
        cfg = source.get(day)
        cfg = cfg if isinstance(cfg, dict) else {}
        closed = bool(cfg.get('closed'))
        open_at = '' if closed else str(cfg.get('open') or '09:00')
        close_at = '' if closed else str(cfg.get('close') or '23:00')
        signature = (closed, open_at, close_at)
        if groups and groups[-1]['signature'] == signature:
            groups[-1]['days'].append(day)
        else:
            groups.append({
                'signature': signature,
                'days': [day],
                'closed': closed,
                'open': open_at,
                'close': close_at,
            })

    rows = []
    for group in groups:
        group_days = group['days']
        label = (
            group_days[0] if len(group_days) == 1
            else f'{group_days[0]} تا {group_days[-1]}'
        )
        rows.append({
            'label': label,
            'open': group['open'],
            'close': group['close'],
            'closed': group['closed'],
        })
    return rows
