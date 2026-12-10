/* Product reviews — menu (Phase «نظرات»).
 *
 * Two surfaces, one data source:
 *   1. #pm-rating  — the rating + latest-review block inside the product
 *      detail dialog, filled from the card's data-rating / data-rating-count
 *      / data-review-quote attributes (the card itself shows only the chip).
 *   2. #reviews-modal — the «همهٔ نظرات» dialog: fetches
 *      /m/<slug>/product/<id>/reviews/ (tenant-scoped JSON) and renders the
 *      summary (average, stars, per-star bars) plus every visible review.
 *
 * No dependencies and no innerHTML: everything is built with DOM APIs so a
 * review comment can never inject markup.
 */
(function () {
  'use strict';

  var modal = document.getElementById('reviews-modal');
  if (!modal) { return; }

  var summaryBox = document.getElementById('rvm-summary');
  var list = document.getElementById('rvm-list');
  var loading = document.getElementById('rvm-loading');
  var empty = document.getElementById('rvm-empty');
  var errorBox = document.getElementById('rvm-error');
  var title = document.getElementById('rvm-title');
  var isOpen = false;
  var prevFocus = null;
  var token = 0; // stale-response guard for the fetch

  function fa(value) {
    return String(value == null ? '' : value).replace(/[0-9]/g, function (d) {
      return '۰۱۲۳۴۵۶۷۸۹'[Number(d)];
    });
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text != null) { node.textContent = text; }
    return node;
  }

  function stars(avg, cls) {
    var wrap = el('span', cls || 'rvm-stars');
    wrap.setAttribute('aria-hidden', 'true');
    var filled = Math.round(Number(avg) || 0);
    for (var i = 1; i <= 5; i++) {
      wrap.appendChild(el('span', 'rvm-star' + (i <= filled ? ' is-on' : ''), '★'));
    }
    return wrap;
  }

  function srSummary(avg, count) {
    return el('span', 'visually-hidden',
      'میانگین امتیاز ' + fa(avg) + ' از ۵ بر اساس ' + fa(count) + ' نظر');
  }

  function setStatus(state) {
    if (loading) { loading.hidden = state !== 'loading'; }
    if (empty) { empty.hidden = state !== 'empty'; }
    if (errorBox) { errorBox.hidden = state !== 'error'; }
  }

  /* ---------------------------------------------------------------- */
  /* 1. Rating block inside the product detail dialog                  */
  /* ---------------------------------------------------------------- */
  function fillProductModal(card) {
    var box = document.getElementById('pm-rating');
    if (!box) { return; }
    box.textContent = '';
    box.hidden = true;
    if (!card) { return; }
    var count = Number(card.dataset.ratingCount || 0);
    var avg = Number(card.dataset.rating || 0);
    if (count <= 0 || avg <= 0) { return; }

    var shown = avg.toFixed(1).replace(/\.0$/, '');
    var row = el('div', 'pm-rating-row');
    row.appendChild(stars(avg, 'rvm-stars pm-stars'));
    row.appendChild(el('b', null, fa(shown)));
    row.appendChild(el('span', 'pm-rating-count', '(' + fa(count) + ' نظر)'));
    row.appendChild(srSummary(shown, count));
    box.appendChild(row);

    // Latest review lives here now (the card itself stays compact).
    var quote = String(card.dataset.reviewQuote || '').trim();
    if (quote) {
      var bq = el('blockquote', 'pm-reviewquote');
      bq.appendChild(el('p', null, '«' + quote + '»'));
      var foot = el('footer', null);
      foot.appendChild(el('span', 'pm-reviewquote-score',
        '★ ' + fa(card.dataset.reviewRating || '')));
      var who = String(card.dataset.reviewName || '') + ' · ' + fa(card.dataset.reviewAt || '');
      foot.appendChild(el('span', null, who.replace(/ ·\s*$/, '')));
      bq.appendChild(foot);
      box.appendChild(bq);
    }

    var openBtn = el('button', 'mlx-reviewlink', 'مشاهدهٔ همهٔ نظرات (' + fa(count) + ')');
    openBtn.type = 'button';
    openBtn.setAttribute('data-reviews-open', card.dataset.id || '');
    openBtn.setAttribute('aria-haspopup', 'dialog');
    openBtn.setAttribute('aria-controls', 'reviews-modal');
    box.appendChild(openBtn);

    box.hidden = false;
  }

  /* ---------------------------------------------------------------- */
  /* 2. «همهٔ نظرات» dialog                                            */
  /* ---------------------------------------------------------------- */
  function renderSummary(data) {
    var s = (data && data.summary) || {};
    var count = Number(s.count || 0);
    summaryBox.textContent = '';

    var head = el('div', 'rvm-head');
    head.appendChild(el('span', 'rvm-avg', fa(s.avg == null ? 0 : s.avg)));
    var col = el('div', 'rvm-headcol');
    col.appendChild(stars(s.avg));
    col.appendChild(el('span', 'rvm-count', fa(count) + ' نظر'));
    col.appendChild(srSummary(s.avg, count));
    head.appendChild(col);
    summaryBox.appendChild(head);

    var bars = el('div', 'rvm-bars');
    var breakdown = s.breakdown || {};
    for (var star = 5; star >= 1; star--) {
      var n = Number(breakdown[String(star)] || 0);
      var pct = count ? Math.round((n / count) * 100) : 0;
      var row = el('div', 'rvm-bar');
      row.appendChild(el('span', 'rvm-bar-star', fa(star) + '★'));
      var track = el('span', 'rvm-bar-track');
      var fill = el('span', 'rvm-bar-fill');
      fill.style.width = pct + '%';
      track.appendChild(fill);
      row.appendChild(track);
      row.appendChild(el('span', 'rvm-bar-n', fa(n)));
      bars.appendChild(row);
    }
    summaryBox.appendChild(bars);
  }

  function renderList(data) {
    list.textContent = '';
    (data.reviews || []).forEach(function (review) {
      var item = el('li', 'rvm-item');
      var head = el('div', 'rvm-item-head');
      var who = el('span', 'rvm-item-who');
      who.appendChild(stars(review.rating, 'rvm-stars rvm-stars--sm'));
      who.appendChild(el('b', null, review.name || 'مشتری'));
      head.appendChild(who);
      head.appendChild(el('span', 'rvm-item-date', fa(review.at || '')));
      item.appendChild(head);
      if (review.comment) { item.appendChild(el('p', null, review.comment)); }
      list.appendChild(item);
    });
  }

  function paint(data) {
    var count = Number((data.summary || {}).count || 0);
    if (count <= 0) {
      summaryBox.hidden = true;
      summaryBox.textContent = '';
      list.textContent = '';
      setStatus('empty');
      return;
    }
    summaryBox.hidden = false;
    renderSummary(data);
    renderList(data);
    setStatus(null);
  }

  function load(productId) {
    var mine = ++token;
    summaryBox.hidden = true;
    summaryBox.textContent = '';
    list.textContent = '';
    setStatus('loading');

    var template = modal.getAttribute('data-url-template') || '';
    var url = template.replace('/0/', '/' + encodeURIComponent(productId) + '/');
    fetch(url, { headers: { 'Accept': 'application/json' } })
      .then(function (res) {
        if (!res.ok) { throw new Error('HTTP ' + res.status); }
        return res.json();
      })
      .then(function (data) {
        if (mine !== token || !isOpen) { return; }
        if (!data || !data.ok) { throw new Error('bad payload'); }
        paint(data);
      })
      .catch(function () {
        if (mine !== token || !isOpen) { return; }
        summaryBox.hidden = true;
        list.textContent = '';
        if (errorBox) { errorBox.textContent = 'نظرات در دسترس نیستند؛ لطفاً دوباره تلاش کنید.'; }
        setStatus('error');
      });
  }

  function open(productId, productName) {
    prevFocus = document.activeElement;
    if (title) {
      title.textContent = productName
        ? 'نظرات «' + productName + '»'
        : 'نظرات مشتری‌ها';
    }
    modal.hidden = false;
    isOpen = true;
    document.body.style.overflow = 'hidden';
    load(productId);
    var closeBtn = modal.querySelector('.mlx-modal-close');
    if (closeBtn) { closeBtn.focus(); }
  }

  function close() {
    if (!isOpen) { return; }
    isOpen = false;
    token++; // drop any in-flight response
    modal.hidden = true;
    var productModal = document.getElementById('product-modal');
    if (!productModal || productModal.hidden) { document.body.style.overflow = ''; }
    if (prevFocus && prevFocus.isConnected && prevFocus.focus) { prevFocus.focus(); }
    prevFocus = null;
  }

  document.addEventListener('click', function (e) {
    if (!e.target || !e.target.closest) { return; }
    var trigger = e.target.closest('[data-reviews-open]');
    if (trigger) {
      e.preventDefault();
      var card = trigger.closest('[data-product]');
      var name = card
        ? (card.dataset.name || '')
        : ((document.getElementById('pm-title') || {}).textContent || '');
      open(trigger.getAttribute('data-reviews-open'), name.trim());
      return;
    }
    if (isOpen && e.target.closest('[data-reviews-close]')) {
      e.preventDefault();
      close();
    }
  });

  // Capture phase: Escape must close ONLY this dialog (the product detail
  // dialog underneath stays open), so the other handler never sees the key.
  document.addEventListener('keydown', function (e) {
    if (!isOpen) { return; }
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
      return;
    }
    if (e.key !== 'Tab') { return; }
    var focusables = Array.prototype.slice.call(
      modal.querySelectorAll('button, [href], input, select, textarea')
    ).filter(function (node) { return !node.disabled; });
    if (!focusables.length) { return; }
    var first = focusables[0];
    var last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    } else if (!modal.contains(document.activeElement)) {
      e.preventDefault();
      first.focus();
    }
  }, true);

  // Called by menu-experience.js whenever the product dialog opens.
  window.KafeyarReviews = {
    fillProductModal: fillProductModal,
    open: open,
    close: close
  };
})();
