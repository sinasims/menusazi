"""Light normalisation for free-text fields (defence in depth).

Django templates auto-escape output, so this is NOT the primary XSS defence.
It removes control characters, normalises unicode/whitespace and trims values
before they are stored, so junk/control bytes don't end up in the DB, SMS,
admin lists or exports.
"""
import re
import unicodedata

# Allow tab/newline/carriage-return; drop other C0 controls and DEL.
_CTRL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
# Collapse runs of spaces/tabs (keep newlines for multiline notes).
_SPACES_RE = re.compile(r'[ \t]+')
# Limit blank lines.
_BLANKS_RE = re.compile(r'\n{3,}')


def clean_plain_text(value, *, max_length=None, multiline=True):
    """Return a cleaned string (or the original value if not a string)."""
    if value is None:
        return value
    if not isinstance(value, str):
        return value
    value = unicodedata.normalize('NFC', value).replace('\x00', '')
    value = value.replace('\r\n', '\n').replace('\r', '\n')
    value = _CTRL_RE.sub('', value)
    value = _SPACES_RE.sub(' ', value)
    if multiline:
        value = _BLANKS_RE.sub('\n\n', value)
        # trim each line's trailing spaces
        value = '\n'.join(line.rstrip() for line in value.split('\n'))
    else:
        value = value.replace('\n', ' ')
        value = _SPACES_RE.sub(' ', value)
    value = value.strip()
    if max_length and len(value) > max_length:
        value = value[:max_length].rstrip()
    return value
