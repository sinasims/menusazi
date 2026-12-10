"""Content-Security-Policy middleware.

Why a middleware instead of hand-tagging ~31 template blocks
------------------------------------------------------------
The policy is ``script-src 'self' 'nonce-…'``. Every inline ``<script>`` and
``<style>`` therefore needs the per-request nonce. Tagging them by hand means
31 edits across 20 templates, and any *new* template that forgets the nonce
silently breaks. Instead this middleware rewrites the rendered HTML once and
stamps the nonce onto every inline block, which also covers templates we do not
own (Django admin, the DRF browsable API, JSON-LD blocks, error pages).

The rewrite is safe here because:

* ``apps.core.sanitize_html`` drops ``<script>``/``<style>`` subtrees from all
  user-supplied rich text, and Django escapes ``{{ }}``, so a raw ``<script>``
  can only ever originate from our own templates;
* a scan of ``templates/`` found zero occurrences of a literal ``<script`` or
  ``<style`` inside a JavaScript string, so the regex cannot corrupt code;
* only ``text/html`` responses are touched, and streaming responses are skipped.

Inline *event handlers* (``onclick``/``onsubmit``/…) cannot be rescued by a
nonce — CSP treats them as inline and blocks them outright. Those were removed
from the templates and replaced by delegated listeners in
``static/src/csp-actions.js``.
"""
import re

from django.conf import settings

# <script> / <style> with no src attribute and no nonce yet.
_INLINE_TAG = re.compile(
    r'<(?P<tag>script|style)(?![^>]*\ssrc\s*=)(?![^>]*\snonce\s*=)(?P<attrs>[^>]*)>',
    re.IGNORECASE,
)

# Directives shared by every mode. Kept as a function so the nonce can be
# interpolated and so report-only/enforce stay byte-identical apart from the
# header name.
def build_policy(nonce, connect_src):
    return '; '.join((
        "default-src 'self'",
        # No 'unsafe-inline' / 'unsafe-eval' anywhere: inline handlers and
        # javascript: URIs are gone from the templates.
        f"script-src 'self' 'nonce-{nonce}'",
        # Blocked outright rather than merely un-nonced.
        "script-src-attr 'none'",
        f"style-src 'self' 'nonce-{nonce}'",
        # 28 one-off style="" attributes remain in the print/receipt templates.
        # A style attribute cannot execute script in any current browser, so
        # this is an accepted, documented exception (see scripts/security_audit).
        "style-src-attr 'unsafe-inline'",
        # data:  -> url("data:image/svg+xml,…") in src/jalali.css
        # blob:  -> model-viewer textures
        "img-src 'self' data: blob:",
        # Vazirmatn is served from /static/fonts/.
        "font-src 'self'",
        # 'self' alone does not cover ws:// in every engine, so the request's
        # own host is spelled out explicitly instead of opening up ws: wholesale.
        f"connect-src {connect_src}",
        # model-viewer builds its worker from a blob URL.
        "worker-src 'self' blob:",
        "child-src 'self' blob:",
        "media-src 'self' blob:",
        "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        # Only reached in report-only mode; keeps violations flowing to
        # /csp-report/ so the log tells us what the enforce pass would block.
        f"report-uri {settings.CSP_REPORT_URI}",
    ))


class ContentSecurityPolicyMiddleware:
    """Stamp the request nonce onto inline blocks and emit the CSP header."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        import secrets

        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        return self.process_response(request, response)

    # ------------------------------------------------------------------ #
    def process_response(self, request, response):
        mode = getattr(settings, 'CSP_MODE', 'off')
        if mode == 'off':
            return response

        nonce = getattr(request, 'csp_nonce', None)
        if not nonce:
            return response

        content_type = response.get('Content-Type', '') or ''
        if 'text/html' not in content_type:
            return response
        if getattr(response, 'streaming', False):
            return response

        try:
            content = response.content
        except Exception:  # noqa: BLE001 - e.g. already-consumed response
            return response

        # Only the HTML body is rewritten; nothing else may be touched.
        try:
            body = content.decode(response.charset or 'utf-8')
        except (LookupError, UnicodeDecodeError):
            # Cannot guarantee a nonce on every inline block, so do not emit a
            # policy that would block scripts we were unable to stamp.
            return response

        stamped, count = _INLINE_TAG.subn(
            lambda m: f'<{m.group("tag")}{m.group("attrs")} nonce="{nonce}">',
            body,
        )
        if count:
            response.content = stamped.encode(response.charset or 'utf-8')
            # The body length changed: refresh the header so proxies do not
            # truncate the response.
            response.headers['Content-Length'] = str(len(response.content))

        # The header goes on every HTML response, stamped or not: an empty
        # page must not silently lose the policy.
        if mode == 'report-only':
            header = 'Content-Security-Policy-Report-Only'
        else:
            header = 'Content-Security-Policy'
        response[header] = build_policy(nonce, self._connect_src(request))
        return response

    # ------------------------------------------------------------------ #
    @staticmethod
    def _connect_src(request):
        """``'self'`` plus this request's own host over ws/wss.

        WebSockets are opened against ``window.location.host`` (see
        ``dashboard-live.js`` / ``courier-live.js``), so naming that exact
        origin keeps ``connect-src`` tight without blanket-allowing ``ws:``.
        """
        host = request.get_host()
        return f"'self' ws://{host} wss://{host}"


class SecurityHeadersMiddleware:
    """Response headers that Django's ``SecurityMiddleware`` has no setting for.

    Django already covers ``X-Content-Type-Options``, HSTS, ``Referrer-Policy``
    and ``Cross-Origin-Opener-Policy`` from settings. ``Permissions-Policy`` and
    ``X-Permitted-Cross-Domain-Policies`` have no Django setting, so they are
    emitted here rather than only in Nginx: that keeps them on every response
    whatever terminates the connection, and lets ``scripts/security_audit.py``
    assert them without needing a live production server.

    ``setdefault`` is used throughout so an upstream proxy may still override a
    value.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        policy = getattr(settings, 'PERMISSIONS_POLICY', '') or ''
        if policy:
            response.headers.setdefault('Permissions-Policy', policy)
        # Legacy Flash/PDF cross-domain policy files: never accept any.
        response.headers.setdefault('X-Permitted-Cross-Domain-Policies', 'none')
        return response
