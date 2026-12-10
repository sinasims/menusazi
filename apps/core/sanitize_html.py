"""Whitelist HTML sanitiser for owner-authored rich text (PRD safety).

The «درباره ما» page renders a store-owned WYSIWYG document, so the stored
markup must be reduced to a fixed set of presentation tags before it ever
reaches the browser: no script/style/iframe, no event handlers, no ``style``
attribute, links only with a safe scheme, and images only from this server's
own media storage. The stdlib ``html.parser`` is used so no dependency is
added (bleach is not installed and new packages are off-limits).
"""
import re

from html import escape
from html.parser import HTMLParser

from django.conf import settings

ALLOWED_TAGS = {
    'p', 'br', 'hr',
    'strong', 'b', 'em', 'i', 'u', 's',
    'ul', 'ol', 'li',
    'h1', 'h2', 'h3', 'h4',
    'blockquote', 'pre', 'code',
    'a', 'img', 'span',
}
VOID_TAGS = {'br', 'hr', 'img'}

# Tags whose entire subtree is dropped (their text content is never safe).
DROP_CONTENT = {
    'script', 'style', 'iframe', 'object', 'embed', 'svg', 'math',
    'form', 'input', 'select', 'textarea', 'noscript', 'template',
}

ALLOWED_ATTRS = {
    'a': {'href', 'title', 'target'},
    'img': {'src', 'alt', 'width', 'height'},
}
GLOBAL_ATTRS = {'class'}

_SAFE_CLASS = re.compile(r'^[a-z0-9_-]{1,32}$')
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')


def _clean_href(value):
    """Allow only http(s), mailto, tel and in-site anchors."""
    value = _CONTROL.sub('', (value or '')).strip()
    if not value:
        return ''
    low = value.lower()
    if low.startswith('//') or low.startswith('.'):
        return ''
    if low.startswith(('#', 'http://', 'https://', 'mailto:', 'tel:')):
        return value
    return ''


def _clean_src(value):
    """Only this server's media files or plain http(s) images."""
    value = _CONTROL.sub('', (value or '')).strip()
    if not value:
        return ''
    media = settings.MEDIA_URL or '/media/'
    if value.startswith(media):
        return value
    low = value.lower()
    if low.startswith(('http://', 'https://')):
        return value
    return ''


def _clean_classes(value):
    tokens = [t for t in (value or '').split() if _SAFE_CLASS.match(t)][:8]
    return ' '.join(tokens)


class _Sanitiser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []
        self.skip_depth = 0

    # -- helpers ---------------------------------------------------------- #
    def _attributes(self, tag, attrs):
        allowed = ALLOWED_ATTRS.get(tag, set()) | GLOBAL_ATTRS
        rendered = []
        for name, value in attrs:
            name = (name or '').lower().strip()
            if not name or name.startswith('on') or name == 'style':
                continue
            if name not in allowed:
                continue
            if name == 'href':
                value = _clean_href(value)
            elif name == 'src':
                value = _clean_src(value)
            elif name == 'class':
                value = _clean_classes(value)
            elif name in ('width', 'height'):
                value = (value or '').strip()
                if not value.isdigit():
                    continue
            elif name == 'target':
                value = '_blank'
            else:
                value = (value or '').strip()
            if value in (None, ''):
                continue
            rendered.append(f' {name}="{escape(value, quote=True)}"')
        if tag == 'a' and any(part.startswith(' target=') for part in rendered):
            rendered.append(' rel="noopener noreferrer"')
        return ''.join(rendered)

    @staticmethod
    def _drop_bare(tag, rendered):
        """A link without a safe href, or an image without a src, is meaningless."""
        if tag == 'a' and ' href=' not in rendered:
            return True
        if tag == 'img' and ' src=' not in rendered:
            return True
        return False

    # -- parser hooks ------------------------------------------------------ #
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.skip_depth:
            if tag in DROP_CONTENT:
                self.skip_depth += 1
            return
        if tag in DROP_CONTENT:
            self.skip_depth = 1
            return
        if tag not in ALLOWED_TAGS:
            return
        rendered = self._attributes(tag, attrs)
        if self._drop_bare(tag, rendered):
            return
        self.parts.append(f'<{tag}{rendered}>')
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self.skip_depth or tag in DROP_CONTENT or tag not in ALLOWED_TAGS:
            return
        rendered = self._attributes(tag, attrs)
        if self._drop_bare(tag, rendered):
            return
        self.parts.append(f'<{tag}{rendered}>')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip_depth:
            if tag in DROP_CONTENT:
                self.skip_depth -= 1
            return
        if tag not in ALLOWED_TAGS or tag in VOID_TAGS or tag not in self.stack:
            return
        while self.stack:
            top = self.stack.pop()
            self.parts.append(f'</{top}>')
            if top == tag:
                break

    def handle_data(self, data):
        if self.skip_depth or not data:
            return
        self.parts.append(escape(data, quote=False))

    def close(self):
        super().close()
        while self.stack:
            self.parts.append(f'</{self.stack.pop()}>')
        self.skip_depth = 0


def sanitize_html(value):
    """Return markup reduced to the whitelist above ('' for empty input)."""
    if not value:
        return ''
    parser = _Sanitiser()
    try:
        parser.feed(str(value))
        parser.close()
    except Exception:  # malformed input must never break the page
        return ''
    return ''.join(parser.parts)
