/* Delegated replacements for inline event handlers.
 *
 * CSP `script-src-attr 'none'` blocks every inline handler (`onclick`,
 * `onsubmit`, `onchange`, …) and every `javascript:` URI, so those attributes
 * cannot be used in any template. Instead a template declares *intent* with a
 * `data-*` attribute and this file performs the action from one shared
 * listener. The value of the attribute carries whatever the old inline
 * attribute used to inline (the confirm message, the URL to copy, …).
 *
 * Include this file on every page that uses a `data-*` action:
 *   templates/base.html              -> 403.html (inherits base)
 *   templates/dashboard/base.html    -> all dashboard pages
 *   templates/500.html              -> data-reload
 *   templates/publicmenu/receipt.html-> data-print
 *   templates/publicmenu/menu.html   -> data-share
 *
 * Actions
 *   form[data-confirm]              -> confirm(message) before submitting
 *   [data-print]                    -> window.print()
 *   [data-reload]                   -> location.reload()
 *   [data-back]                     -> history.back()
 *   [data-copy]                     -> clipboard copy, falls back to execCommand
 *   [data-share]                    -> Web Share API, falls back to copy URL
 *   select[data-store-switch]       -> navigate to ?store=<value>
 *   [data-submit-on-change]         -> submit the enclosing form
 */
(function () {
  'use strict';

  function closest(el, selector) {
    return el && el.closest ? el.closest(selector) : null;
  }

  /* ---------- form[data-confirm] ---------- */
  document.addEventListener('submit', function (event) {
    var form = closest(event.target, 'form[data-confirm]');
    if (!form) return;
    var message = form.getAttribute('data-confirm');
    if (message && !window.confirm(message)) {
      event.preventDefault();
    }
  }, false);

  /* ---------- [data-copy] ---------- */
  function markCopied(el) {
    el.textContent = '✓ کپی شد';
  }

  function copyLegacy(text, onDone) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
    ta.remove();
    if (ok) onDone();
  }

  function copyText(text, el) {
    var done = function () { markCopied(el); };
    // Clipboard API needs a secure context; LAN/http deployments fall back.
    if (navigator.clipboard && navigator.clipboard.writeText &&
        window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, function () {
        copyLegacy(text, done);
      });
      return;
    }
    copyLegacy(text, done);
  }

  /* ---------- click actions ---------- */
  document.addEventListener('click', function (event) {
    var el;

    el = closest(event.target, '[data-copy]');
    if (el) {
      event.preventDefault();
      copyText(el.getAttribute('data-copy') || '', el);
      return;
    }

    el = closest(event.target, '[data-print]');
    if (el) {
      event.preventDefault();
      window.print();
      return;
    }

    el = closest(event.target, '[data-reload]');
    if (el) {
      event.preventDefault();
      window.location.reload();
      return;
    }

    el = closest(event.target, '[data-back]');
    if (el) {
      event.preventDefault();
      window.history.back();
    }

    el = closest(event.target, '[data-share]');
    if (el) {
      event.preventDefault();
      shareUrl(el);
      return;
    }
  }, false);

  /* ---------- [data-share] ---------- */
  function shareUrl(el) {
    var title = el.getAttribute('data-share-title') || document.title;
    var text = el.getAttribute('data-share-text') || '';
    var url = el.getAttribute('data-share-url') || window.location.href;

    var shareData = { title: title, text: text, url: url };

    // Web Share API: check availability AND canShare (may be undefined)
    var hasShare = navigator.share && typeof navigator.canShare === 'function' && navigator.canShare(shareData);
    if (hasShare) {
      navigator.share(shareData).catch(function () {
        // User cancelled or share failed; fall back to copy
        copyUrl(url, el);
      });
      return;
    }
    // No Web Share API or canShare returned false
    copyUrl(url, el);
  }

  function copyUrl(url, el) {
    var done = function () {
      var original = el.textContent;
      el.textContent = '✓ لینک کپی شد';
      el.disabled = true;
      setTimeout(function () {
        el.textContent = original;
        el.disabled = false;
      }, 2000);
    };
    if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext) {
      navigator.clipboard.writeText(url).then(done, function () {
        copyLegacy(url, done);
      });
      return;
    }
    copyLegacy(url, done);
  }

  /* ---------- change actions ---------- */
  document.addEventListener('change', function (event) {
    var el = event.target;
    if (!el || !el.matches) return;

    if (el.matches('select[data-store-switch]')) {
      window.location.href = '?store=' + encodeURIComponent(el.value);
      return;
    }

    if (el.matches('[data-submit-on-change]')) {
      if (el.form) el.form.submit();
    }
  }, false);
})();
