"""Persian formatting helpers shared across the platform."""
from decimal import Decimal

_PERSIAN_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
_ARABIC_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩', '۰۱۲۳۴۵۶۷۸۹')


def fa_digits(value) -> str:
    """Convert Latin (or Arabic-Indic) digits to Persian digits."""
    return str(value).translate(_PERSIAN_DIGITS).translate(_ARABIC_DIGITS)


def fa_int(value) -> str:
    """``1234567`` -> ``۱٬۲۳۴٬۵۶۷`` (Persian digits, Persian thousands sep)."""
    number = int(Decimal(str(value)))
    return fa_digits(f'{number:,}').replace(',', '٬')


def fa_money(value) -> str:
    """Format a Toman amount: ``۱٬۲۳۴٬۵۶۷ تومان``."""
    return f'{fa_int(value)} تومان'


def fa_time(dt) -> str:
    """``14:05`` style time with Persian digits."""
    if dt is None:
        return ''
    return fa_digits(dt.strftime('%H:%M'))
