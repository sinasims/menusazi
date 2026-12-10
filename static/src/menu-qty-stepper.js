/* KafeYar — persistent quantity stepper on product cards.
   Loaded AFTER menu-cart.js and menu-experience.js. All cart state, pricing and
   persistence stay in menu-cart.js; this file only builds the buttons and
   reflects cart counts on the cards. */
(function () {
  'use strict';

  function fa(n) {
    return String(n).replace(/\d/g, function (d) {
      return '۰۱۲۳۴۵۶۷۸۹'[Number(d)];
    });
  }

  function build() {
    document.querySelectorAll('.add-to-cart').forEach(function (btn) {
      var article = btn.closest('[data-product]');
      if (!article || article.querySelector('[data-qty-stepper]')) return;
      var box = document.createElement('div');
      box.className = 'mlx-stepper hidden';
      box.setAttribute('data-qty-stepper', article.dataset.id || '');
      box.innerHTML =
        '<button type="button" class="mlx-step-btn" data-step="-1" aria-label="کاهش تعداد">−</button>' +
        '<span class="mlx-step-count" data-step-count>۱</span>' +
        '<button type="button" class="mlx-step-btn" data-step="1" aria-label="افزایش تعداد">+</button>';
      if (btn.parentNode) btn.parentNode.insertBefore(box, btn.nextSibling);
    });
  }

  document.addEventListener('click', function (e) {
    var hit = e.target.closest ? e.target.closest('[data-step]') : null;
    if (!hit || !window.KafeyarCart) return;
    var box = hit.closest('[data-qty-stepper]');
    if (!box) return;
    if (box.id === 'pm-stepper') return; // handled by menu-experience modal logic
    e.preventDefault();
    var id = Number(box.dataset.qtyStepper);
    var delta = Number(hit.dataset.step);
    var card = box.closest('[data-product]');
    var key = (window.KafeyarCart && window.KafeyarCart.currentKey) ? window.KafeyarCart.currentKey(card) : '';
    window.KafeyarCart.mutate(function (cart) {
      var idx = -1;
      if (key) cart.forEach(function (x, i) { if (x.key === key) idx = i; });
      else cart.forEach(function (x, i) { if (Number(x.id) === id) idx = i; });
      if (idx < 0) return;
      if (delta > 0) {
        var left = (window.KafeyarCart && window.KafeyarCart.stockLeft)
          ? window.KafeyarCart.stockLeft(id) : null;
        if (left !== null && left <= 0) return; // stock exhausted: never oversell
        cart[idx].qty = Math.min(50, Number(cart[idx].qty || 0) + 1);
      } else {
        cart[idx].qty = Number(cart[idx].qty || 0) - 1;
        if (cart[idx].qty < 1) cart.splice(idx, 1);
      }
    });
  });

  window.KafeyarStepper = {
    sync: function (cart) {
      build();
      var lines = cart || [];
      document.querySelectorAll('[data-qty-stepper]').forEach(function (box) {
        var id = Number(box.dataset.qtyStepper);
        var isModal = box.id === 'pm-stepper';
        var card = isModal
          ? (document.querySelector('.mlx-modal:not([hidden]) [data-product]') ? null : null)
          : box.closest('[data-product]');
        // For modal, find current card from menu-experience state via DOM marker
        if (isModal) {
          card = document.querySelector('[data-product]._modal-current') || window._kafeyarCurrentCard || null;
        }
        var key = (window.KafeyarCart && window.KafeyarCart.currentKey) ? window.KafeyarCart.currentKey(card) : '';
        var qty = 0;
        if (key) {
          lines.forEach(function (x) { if (x.key === key) qty += Number(x.qty || 0); });
        } else {
          lines.forEach(function (x) { if (Number(x.id) === id) qty += Number(x.qty || 0); });
        }
        var btn = isModal ? document.getElementById('pm-add') : (box.parentNode ? box.parentNode.querySelector('.add-to-cart') : null);
        box.classList.toggle('hidden', qty === 0);
        if (btn) btn.classList.toggle('hidden', qty > 0);
        var count = box.querySelector('[data-step-count]');
        if (count) count.textContent = fa(qty);
        // Grey out "+" once the product's stock is used up in the cart, and
        // explain why in the tooltip (a disabled button swallows the click).
        var incBtn = box.querySelector('[data-step="1"]');
        if (incBtn) {
          var left = (window.KafeyarCart && window.KafeyarCart.stockLeft)
            ? window.KafeyarCart.stockLeft(id) : null;
          var capped = left !== null && left <= 0;
          incBtn.disabled = capped;
          incBtn.title = (capped && window.KafeyarCart.stockMessage)
            ? window.KafeyarCart.stockMessage(id, card ? card.dataset.name : '')
            : '';
        }
      });
    }
  };

  if (window.KafeyarCart) window.KafeyarStepper.sync(window.KafeyarCart.get());
})();
