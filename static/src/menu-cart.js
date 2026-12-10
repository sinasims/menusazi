/* Public menu: localStorage cart, checkout and reservation sheets.
   No framework — the public menu must stay fast on mobile connections. */
(function () {
  'use strict';

  var cfg = window.KAFEYAR_ORDER_CONFIG || {};
  var slug = (window.location.pathname.match(/\/m\/([^/]+)\//) || [])[1] || 'store';
  var CART_KEY = 'kafeyar_cart_' + slug;
  var PENDING_KEY = 'kafeyar_cart_pending_' + slug;
  var CHECKOUT_KEY = 'kafeyar_checkout_key_' + slug;
  /* Per-product stock straight from the menu markup. An article WITHOUT the
     data-stock attribute is unlimited (stock IS NULL), so it never lands here.
     The server re-validates and reserves stock — this only keeps the cart from
     promising more than the store can serve. */
  var STOCK = {};
  document.querySelectorAll('[data-product][data-stock]').forEach(function (a) {
    STOCK[Number(a.dataset.id)] = Number(a.dataset.stock);
  });
  var cart = [];
  try { cart = JSON.parse(localStorage.getItem(CART_KEY) || '[]') || []; } catch (e) { cart = []; }
  function readPending() {
    try { var v = JSON.parse(localStorage.getItem(PENDING_KEY) || 'null'); return Array.isArray(v) ? v : null; } catch (e) { return null; }
  }
  function clearPending() { try { localStorage.removeItem(PENDING_KEY); } catch (e) {} }

  function $(id) { return document.getElementById(id); }
  function fa(n) {
    return String(n).replace(/\d/g, function (d) {
      return '۰۱۲۳۴۵۶۷۸۹'[Number(d)];
    });
  }
  function money(n) { return fa(Math.round(Number(n) || 0).toLocaleString('en-US')); }

  /* Live per-item pricing: base + selected variant + chosen modifiers.
     The cart stores the variant in `price` and modifiers in `options`, so
     itemTotal() adds modifiers exactly once. Server pricing stays authoritative. */
  function variantDelta(article) {
    var v = article.querySelector('.variant-option[data-selected="1"]');
    return v ? Number(v.dataset.variantPrice || 0) : 0;
  }
  function optionsDelta(article) {
    var sum = 0;
    article.querySelectorAll('.mod-option:checked').forEach(function (input) {
      sum += Number(input.dataset.optionPrice || 0);
    });
    return sum;
  }
  function unitPrice(article) {
    return Number(article.dataset.price || 0) + variantDelta(article) + optionsDelta(article);
  }
  function refreshCardPrice(article) {
    var b = article.querySelector('.mlx-price b');
    if (b) b.textContent = money(unitPrice(article));
    if (window.KafeyarMotion && window.KafeyarMotion.pricePop) window.KafeyarMotion.pricePop(b);
  }
  window.KafeyarPricing = { unitPrice: unitPrice, refresh: refreshCardPrice, fmt: money };

  function save() {
    try { localStorage.setItem(CART_KEY, JSON.stringify(cart)); } catch (e) {}
  }
  function csrf() {
    var input = document.querySelector('#checkout-form [name=csrfmiddlewaretoken], #reserve-form [name=csrfmiddlewaretoken]');
    return input ? input.value : '';
  }
  function newKey() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'k' + Date.now() + Math.floor(Math.random() * 1e6);
  }

  /* The checkout idempotency key must be STABLE across retries: if the order
     was committed but the gateway failed to start, resubmitting the SAME cart
     must reuse that order instead of creating another one. The key is bound
     to a fingerprint of the cart it was issued for — editing the cart (or an
     empty/changed one after checkout) naturally yields a fresh key. */
  function cartFingerprint() {
    // Only the lines that actually get ordered define the payload, so the
    // idempotency key follows them: a line flipping to ناموجود changes the
    // payload and must not reuse the previous key.
    try { return JSON.stringify(availableLines()); } catch (e) { return String(cart.length); }
  }
  function checkoutKey() {
    var fp = cartFingerprint();
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(CHECKOUT_KEY) || 'null'); } catch (e) { saved = null; }
    if (saved && saved.k && saved.h === fp) return saved.k;
    var k = newKey();
    try { localStorage.setItem(CHECKOUT_KEY, JSON.stringify({ k: k, h: fp })); } catch (e) {}
    return k;
  }

  /* Online orders snapshot the cart before paying: when the gateway cancel/return
     flow lands the customer back on the menu, the previous cart is restored. */
  function settlePending() {
    if (new URLSearchParams(window.location.search).get('paid') === '1') { clearPending(); return; }
    var pending = readPending();
    if (pending && pending.length) { cart = pending; save(); clearPending(); render(); }
  }
  settlePending();

  // A backgrounded tab misses other customers buying the last unit — re-check
  // whenever the menu comes back to the foreground with a non-empty cart.
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && cart.length) refreshStock();
  });

  function itemTotal(item) {
    var extra = (item.options || []).reduce(function (s, o) { return s + Number(o.price_delta || 0); }, 0);
    return (Number(item.price || 0) + extra) * Number(item.qty || 0);
  }
  function grandTotal() {
    return availableLines().reduce(function (s, item) { return s + itemTotal(item); }, 0);
  }
  function itemCount() {
    return availableLines().reduce(function (s, item) { return s + Number(item.qty || 0); }, 0);
  }

  /* How many more units of a product may still enter the cart. Stock is a
     product-level figure shared by every variant/modifier line, exactly like
     the server-side check in orders/services.py — returns null when the
     product is unlimited. */
  function stockLeft(productId) {
    var id = Number(productId);
    if (!(id in STOCK) || STOCK[id] === null) return null; // unlimited
    var used = 0;
    cart.forEach(function (x) { if (Number(x.id) === id) used += Number(x.qty || 0); });
    return STOCK[id] - used;
  }

  /* A line is ناموجود when the cart holds MORE of that product than the store
     still has (stock0 included). Such lines stay visible with a badge but are
     never counted, priced or sent to the server — the rest of the cart can
     still be ordered. Holding the very last unit (left === 0) stays valid. */
  function isOos(item) {
    var left = stockLeft(item.id);
    return left !== null && left < 0;
  }
  function availableLines() {
    return cart.filter(function (x) { return !isOos(x); });
  }

  /* Keep the menu cards in step with a fresh snapshot: a product that just
     sold out gets the ناموجود overlay and loses its add/stepper controls. */
  function syncCards() {
    document.querySelectorAll('[data-product]').forEach(function (a) {
      var id = Number(a.dataset.id);
      if (!(id in STOCK) || STOCK[id] === null) return; // unlimited stock is never touched
      var oos = STOCK[id] <= 0;
      // 1–4 units left → keep the «فقط N دونه باقی مونده» chip in step with the
      // refreshed snapshot (it is rendered server-side for the first paint).
      var tags = a.querySelector('.mlx-tags');
      var low = tags ? tags.querySelector('[data-lowstock]') : null;
      var scarce = STOCK[id] > 0 && STOCK[id] < 5;
      if (scarce) {
        if (!low && tags) {
          low = document.createElement('span');
          low.className = 'mlx-tag mlx-tag--low';
          low.dataset.lowstock = '1';
          tags.insertBefore(low, tags.firstChild);
        }
        if (low) low.textContent = 'فقط ' + fa(STOCK[id]) + ' دونه باقی مونده';
      } else if (low && low.parentNode) {
        low.parentNode.removeChild(low);
      }
      var media = a.querySelector('.mlx-media');
      var badge = media ? media.querySelector('.mlx-oos') : null;
      var add = a.querySelector('.add-to-cart');
      var stepper = a.querySelector('[data-qty-stepper]');
      if (oos) {
        if (!badge && media) {
          badge = document.createElement('span');
          badge.className = 'mlx-oos';
          badge.dataset.dynamic = '1';
          badge.textContent = 'ناموجود';
          media.appendChild(badge);
        }
        if (add) { add.classList.add('hidden'); add.dataset.oosHidden = '1'; }
        if (stepper) stepper.classList.add('hidden');
      } else {
        if (badge && badge.dataset.dynamic && badge.parentNode) badge.parentNode.removeChild(badge);
        if (add && add.dataset.oosHidden) {
          add.classList.remove('hidden');
          delete add.dataset.oosHidden;
        }
      }
    });
  }

  /* Ask the server what is still in stock: the page snapshot goes stale the
     moment another customer buys the last unit. Called when the cart sheet
     opens, when the tab returns to the foreground and before checkout. */
  function refreshStock() {
    if (!cfg.stockUrl) return Promise.resolve();
    var ids = {};
    Object.keys(STOCK).forEach(function (k) { ids[k] = 1; });
    cart.forEach(function (x) { ids[Number(x.id)] = 1; });
    var list = Object.keys(ids);
    if (!list.length) return Promise.resolve();
    return fetch(cfg.stockUrl + '?ids=' + list.join(','), { headers: { 'Accept': 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || !data.ok || !data.stock) return;
        list.forEach(function (id) {
          if (!Object.prototype.hasOwnProperty.call(data.stock, id)) {
            if (id in STOCK) STOCK[id] = 0; // unpublished → cannot be ordered
            return;
          }
          var value = data.stock[id];
          if (value === null) delete STOCK[id]; // unlimited: back to "absent"
          else STOCK[id] = value;
        });
        render();
      })
      .catch(function () { /* offline or rate-limited: keep the page snapshot */ });
  }

  function render() {
    var lines = $('cart-lines');
    var empty = $('cart-empty');
    var bar = $('cart-bar');
    if (lines) lines.innerHTML = '';

    cart.forEach(function (item, index) {
      if (!lines) return;
      var row = document.createElement('div');
      row.className = 'flex items-center justify-between gap-2 rounded-xl border border-stone-200 p-2 text-xs dark:border-stone-700';
      var desc = (item.options || []).map(function (o) { return o.name; }).join('، ');
      var left = stockLeft(item.id);
      var oos = isOos(item);
      var incCapped = !oos && left !== null && left <= 0;
      if (oos) row.className += ' mlx-line-oos';
      row.innerHTML =
        '<div class="min-w-0 flex-1">' +
          '<p class="truncate font-black mlx-line-name">' + escapeHtml(item.name) +
            (oos ? ' <span class="mlx-line-badge">ناموجود</span>' : '') + '</p>' +
          (desc ? '<p class="truncate text-[10px] muted text-stone-400">' + escapeHtml(desc) + '</p>' : '') +
          '<p class="mt-0.5 font-bold mlx-line-price">' + money(itemTotal(item)) + ' تومان</p>' +
        '</div>' +
        '<div class="flex shrink-0 items-center gap-1">' +
          (oos ? '' :
            '<button type="button" data-dec="' + index + '" class="grid h-7 w-7 place-items-center rounded-lg bg-stone-100 dark:bg-stone-800">−</button>' +
            '<span class="w-6 text-center font-black">' + fa(item.qty) + '</span>' +
            '<button type="button" data-inc="' + index + '"' + (incCapped ? ' disabled' : '') +
              ' class="grid h-7 w-7 place-items-center rounded-lg bg-stone-100 dark:bg-stone-800">+</button>') +
          '<button type="button" data-del="' + index + '" class="mr-1 text-stone-400 hover:text-red-500">✕</button>' +
        '</div>';
      lines.appendChild(row);
    });

    if (empty) empty.classList.toggle('hidden', cart.length > 0);
    if ($('cart-total')) $('cart-total').textContent = money(grandTotal());
    if ($('bar-total')) $('bar-total').textContent = money(grandTotal());
    if ($('cart-count')) $('cart-count').textContent = fa(itemCount());
    if ($('bar-count')) $('bar-count').textContent = fa(itemCount());
    if (bar) bar.classList.toggle('hidden', cart.length === 0);
    if ($('place-order')) $('place-order').disabled = availableLines().length === 0;
    if (window.KafeyarMotion && window.KafeyarMotion.syncCart) window.KafeyarMotion.syncCart(itemCount());
    if (window.KafeyarStepper && window.KafeyarStepper.sync) window.KafeyarStepper.sync(cart);
    // KafeyarStepper.sync re-shows every stepper with qty > 0 — take the
    // controls of sold-out products away again right after it.
    syncCards();
  }

  function escapeHtml(str) {
    return String(str).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // ---------- add to cart ----------
  document.querySelectorAll('.add-to-cart').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var article = btn.closest('[data-product]');
      if (!article) return;
      var variantBtn = article.querySelector('.variant-option[data-selected="1"]');
      var options = [];
      article.querySelectorAll('.mod-option:checked').forEach(function (input) {
        var label = input.closest('label');
        options.push({
          id: Number(input.dataset.optionId),
          name: (label ? label.textContent : '').trim(),
          price_delta: Number(input.dataset.optionPrice || 0)
        });
      });
      var id = Number(btn.dataset.addId);
      var variantId = variantBtn ? Number(variantBtn.dataset.variantId) : null;
      var variantName = variantBtn ? variantBtn.textContent.trim() : '';
      var extraTotal = options.reduce(function (s, o) { return s + o.price_delta; }, 0);
      var key = [id, variantId || 0, options.map(function (o) { return o.id; }).sort().join(',')].join('|');
      var found = cart.find(function (x) { return x.key === key; });
      var left = stockLeft(id);
      if (left !== null && left <= 0) {
        // Never fail silently: #order-message lives inside the checkout sheet,
        // which is usually closed at this moment — toast the reason instead.
        toast(stockMessage(id, btn.dataset.addName));
        return;
      }
      if (found) {
        found.qty = Math.min(50, found.qty + 1);
      } else {
        cart.push({
          key: key, id: id, name: btn.dataset.addName,
          price: Number(btn.dataset.addPrice || article.dataset.price || 0) + variantDelta(article),
          variant_id: variantId, variant_name: variantName,
          options: options, qty: 1
        });
      }
      save();
      render();
    });
  });

  // ---------- variant + modifier selection ----------
  document.querySelectorAll('[data-product]').forEach(function (article) {
    var scope = article.dataset.id;
    article.querySelectorAll('.variant-option').forEach(function (v) {
      v.addEventListener('click', function () {
        // Radio behaviour: a product that has variants always keeps exactly one
        // selected, so a "no variant" cart line can never be created. The
        // selected state lives only in data-selected (menu-lux.css styles it).
        if (v.dataset.selected === '1') return;
        article.querySelectorAll('.variant-option').forEach(function (x) {
          x.dataset.selected = '0';
        });
        v.dataset.selected = '1';
        refreshCardPrice(article);
        if (window.KafeyarStepper && window.KafeyarStepper.sync) window.KafeyarStepper.sync(cart);
      });
    });
    article.querySelectorAll('.mod-option').forEach(function (input) {
      input.addEventListener('change', function () {
        if (input.checked) {
          var max = Number(input.dataset.groupMax || 1);
          var checked = Array.prototype.slice.call(
            article.querySelectorAll('.mod-option[data-group-id="' + input.dataset.groupId + '"]:checked')
          );
          if (checked.length > max) input.checked = false;
        }
        refreshCardPrice(article);
        if (window.KafeyarStepper && window.KafeyarStepper.sync) window.KafeyarStepper.sync(cart);
      });
    });
  });

  // ---------- cart interactions ----------
  document.addEventListener('click', function (e) {
    var target = e.target;
    var inc = target.closest('[data-inc]');
    var dec = target.closest('[data-dec]');
    var del = target.closest('[data-del]');
    if (inc) {
      var line = cart[Number(inc.dataset.inc)];
      var leftInc = line ? stockLeft(line.id) : 0;
      if (leftInc === null || leftInc > 0) {
        line.qty = Math.min(50, line.qty + 1);
      } else if (line) {
        toast(stockMessage(line.id, line.name)); // capped: always say why
      }
    }
    else if (dec) {
      var i = Number(dec.dataset.dec);
      cart[i].qty -= 1;
      if (cart[i].qty < 1) cart.splice(i, 1);
    } else if (del) { cart.splice(Number(del.dataset.del), 1); }
    else { return; }
    save();
    render();
  });

  function openSheet(name) {
    var sheet = $(name + '-sheet');
    var overlay = $(name + '-overlay');
    if (sheet) sheet.classList.remove('hidden');
    if (overlay) overlay.classList.remove('hidden');
    if (window.KafeyarMotion && window.KafeyarMotion.cartOpen) window.KafeyarMotion.cartOpen(name);
    document.body.style.overflow = 'hidden';
    if (name === 'cart') { render(); refreshStock(); }
    var focusables = sheet ? Array.prototype.slice.call(sheet.querySelectorAll('button, [href], input, select, textarea')).filter(function (el) { return !el.disabled; }) : [];
    if (focusables.length && document.activeElement === document.body) { focusables[0].focus(); }
  }
  function closeSheet(name) {
    var sheet = $(name + '-sheet');
    var overlay = $(name + '-overlay');
    if (window.KafeyarMotion && window.KafeyarMotion.cartClose && window.KafeyarMotion.cartClose(name)) return;
    if (sheet) sheet.classList.add('hidden');
    if (overlay) overlay.classList.add('hidden');
    document.body.style.overflow = '';
  }

  if ($('open-cart')) $('open-cart').addEventListener('click', function () { openSheet('cart'); });
  if ($('cart-bar-btn')) $('cart-bar-btn').addEventListener('click', function () { openSheet('cart'); });
  if ($('close-cart')) $('close-cart').addEventListener('click', function () { closeSheet('cart'); });
  if ($('cart-overlay')) $('cart-overlay').addEventListener('click', function () { closeSheet('cart'); });
  if ($('open-reserve')) $('open-reserve').addEventListener('click', function () { openSheet('reserve'); });
  if ($('close-reserve')) $('close-reserve').addEventListener('click', function () { closeSheet('reserve'); });
  if ($('reserve-overlay')) $('reserve-overlay').addEventListener('click', function () { closeSheet('reserve'); });

  function note(id, message, ok) {
    var el = $(id);
    if (!el) return;
    el.textContent = message;
    el.classList.remove('hidden');
    el.classList.toggle('bg-emerald-50', !!ok);
    el.classList.toggle('text-emerald-700', !!ok);
    el.classList.toggle('bg-red-50', !ok);
    el.classList.toggle('text-red-600', !ok);
  }

  /* ---------- stock feedback ------------------------------------------------
     A blocked add used to fail silently: #order-message lives inside the
     checkout sheet, which is closed while the customer is still browsing.
     #mlx-toast (role=status) carries every stock limit instead.              */
  var toastTimer = null;

  /* Why a product can't take another unit — shared by the card, the product
     dialog and the cart sheet so every cap explains itself identically. */
  function stockMessage(productId, name) {
    var id = Number(productId);
    var stock = STOCK[id];
    var label = name || 'این محصول';
    if (stock === 0) return 'موجودی «' + label + '» تمام شده است.';
    var left = stockLeft(id);
    if (left !== null && left <= 0) {
      return 'فقط ' + fa(stock) + ' عدد از «' + label + '» موجود است و همهٔ آن در سبد شماست.';
    }
    return 'فقط ' + fa(stock) + ' عدد از «' + label + '» موجود است.';
  }

  function toast(message) {
    var el = $('mlx-toast');
    if (!el) return;
    el.textContent = message;
    // Set the visible state synchronously: a rAF-gated class would stay hidden
    // in a throttled/background tab, and the message must never be invisible.
    el.hidden = false;
    el.classList.add('is-on');
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      el.classList.remove('is-on');
      toastTimer = window.setTimeout(function () { el.hidden = true; }, 260);
    }, 3200);
  }

  // ---------- delivery address visibility ----------
  function syncAddress() {
    var type = $('order-type');
    var wrap = $('address-wrap');
    if (type && wrap) wrap.classList.toggle('hidden', type.value !== 'delivery');
  }
  if ($('order-type')) {
    $('order-type').addEventListener('change', syncAddress);
    syncAddress();
  }

  // ---------- saved addresses (signed-in customers only) ----------
  // The select is rendered only when the session carries saved addresses;
  // guests keep the plain textarea with no behaviour change at all.
  if ($('saved-address')) {
    $('saved-address').addEventListener('change', function () {
      var pick = this.value;
      var box = $('customer-address');
      if (!box) return;
      var opt = this.options[this.selectedIndex];
      if (pick && pick !== 'new' && opt && opt.dataset.addr) {
        box.value = opt.dataset.addr;
      } else if (pick === 'new') {
        box.value = '';
        box.focus();
      }
    });
  }

  // ---------- coupon apply ----------
  // The button only validates the entered code against the current cart via
  // the read-only endpoint. Placing the order stays with the checkout submit.
  var applyCouponBtn = $('apply-coupon');
  function runCouponValidate() {
    var input = $('coupon-code');
    var code = input ? (input.value || '').trim() : '';
    if (!code) { note('order-message', 'لطفاً کد تخفیف را وارد کنید.', false); return Promise.resolve(null); }
    applyCouponBtn.disabled = true;
    return fetch(cfg.validateCouponUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      body: JSON.stringify({
        items: cart.map(function (x) {
          return {
            product_id: x.id, quantity: x.qty,
            variant_id: x.variant_id || null,
            option_ids: (x.options || []).map(function (o) { return o.id; })
          };
        }),
        coupon_code: code,
        phone: ($('customer-phone') ? $('customer-phone').value.trim() : ''),
      })
    }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
      .then(function (res) {
        applyCouponBtn.disabled = false;
        var data = res.data || {};
        if (!res.ok || !data.ok) {
          note('order-message', data.error || 'کد تخفیف معتبر نیست.', false);
          return null;
        }
        note('order-message', 'کد تخفیف «' + code + '» معتبر است.' + (data.discount ? ' تخفیف «' + money(data.discount) + '» تومان از سبد شما کسر می‌شود.' : '') + ' برای اعمال نهایی، سفارش را ثبت کنید.', true);
        return data;
      })
      .catch(function (err) {
        applyCouponBtn.disabled = false;
        note('order-message', (err && err.message) || 'بررسی کد تخفیف ناممکن بود.', false);
        return null;
      });
  }
  if (applyCouponBtn) {
    applyCouponBtn.addEventListener('click', function () { runCouponValidate(); });
  }

  // ---------- checkout options per order type -------------------------------
  function syncCheckoutOptions() {
    var type = $('order-type');
    if (!type) return;
    var mode = type.value;
    var isTable = mode === 'table';
    var isDelivery = mode === 'delivery';

    var tableWrap = $('table-wrap');
    if (tableWrap) tableWrap.classList.toggle('hidden', !isTable);
    var addressWrap = $('address-wrap');
    if (addressWrap) addressWrap.classList.toggle('hidden', !isDelivery);
    var zoneWrap = $('delivery-zone-wrap');
    if (zoneWrap) zoneWrap.classList.toggle('hidden', !isDelivery);
    var zoneSelect = $('delivery-zone');
    if (zoneSelect) zoneSelect.required = isDelivery;

    var allowed = isDelivery ? ['online', 'cod'] : ['online', 'counter'];
    document.querySelectorAll('input[name=payment_method]').forEach(function (radio) {
      var ok = allowed.indexOf(radio.value) !== -1;
      var label = radio.closest('label');
      if (label) label.classList.toggle('hidden', !ok);
      radio.disabled = !ok;
      if (!ok && radio.checked) radio.checked = false;
    });
    var chosen = document.querySelector('input[name=payment_method]:checked:not([disabled])');
    if (!chosen) {
      var first = document.querySelector('input[name=payment_method]:not([disabled])');
      if (first) first.checked = true;
    }
  }
  if ($('order-type')) {
    $('order-type').addEventListener('change', syncCheckoutOptions);
    syncCheckoutOptions();
  }

  // ---------- checkout ----------
  if ($('checkout-form')) {
    $('checkout-form').addEventListener('submit', function (e) {
      e.preventDefault();
      if (!cart.length) { note('order-message', 'سبد خرید خالی است.', false); return; }
      if (!availableLines().length) {
        note('order-message', 'هیچ‌کدام از اقلام سبد در دسترس نیستند؛ لطفاً ناموجودها را حذف کنید.', false);
        return;
      }
      if ($('order-type') && $('order-type').value === 'table' && (!$('order-table') || !$('order-table').value)) {
        note('order-message', 'لطفاً میز خود را انتخاب کنید.', false); return;
      }
      var method = document.querySelector('input[name=payment_method]:checked');
      var submit = $('place-order');
      submit.disabled = true;
      submit.textContent = 'در حال ثبت سفارش…';
      // One last stock check: the page snapshot may be older than another
      // customer's purchase of the last unit. Whatever sold out meanwhile is
      // dropped from the payload instead of failing the whole order.
      refreshStock().then(function () { sendOrder(submit, method); });

      function sendOrder(submit, method) {
        var lines = availableLines();
        if (!lines.length) {
          note('order-message', 'موجودی اقلام سبد تمام شد؛ لطفاً ناموجودها را حذف کنید.', false);
          submit.disabled = false;
          submit.textContent = 'ثبت سفارش';
          return;
        }
        var payload = {
          items: lines.map(function (x) {
            return {
              product_id: x.id, quantity: x.qty,
              variant_id: x.variant_id || null,
              option_ids: (x.options || []).map(function (o) { return o.id; })
            };
          }),
          order_type: $('order-type') ? $('order-type').value : 'pickup',
          payment_method: method ? method.value : 'counter',
          customer_name: $('customer-name').value.trim(),
          phone: $('customer-phone').value.trim(),
          address: $('customer-address').value.trim(),
          note: $('customer-note').value.trim(),
          coupon_code: $('coupon-code') ? $('coupon-code').value.trim() : '',
          delivery_zone: ($('order-type') && $('order-type').value === 'delivery'
            && $('delivery-zone')) ? $('delivery-zone').value : '',
          table_token: $('order-type') && $('order-type').value === 'table'
            ? (($('order-table') && $('order-table').value) || '') : (cfg.tableToken || ''),
          idempotency_key: checkoutKey()
        };
        fetch(cfg.createUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
          body: JSON.stringify(payload)
        }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
          .then(function (res) {
            if (!res.ok || !res.data.ok) throw new Error(res.data.error || 'خطایی رخ داد.');
            if (res.data.warning) {
              // The order IS committed, only the gateway failed to start. Keep
              // the cart and its idempotency key: pressing the button again (or
              // retrying from the status page) reuses THIS order.
              note('order-message', res.data.warning, false);
              submit.disabled = false;
              submit.textContent = 'ثبت سفارش';
              setTimeout(function () { window.location.href = res.data.status_url; }, 1500);
              return;
            }
            note('order-message', 'سفارش ثبت شد.' + (res.data.redirect_url ? ' در حال انتقال به درگاه پرداخت…' : ''), true);
            if (res.data.redirect_url) {
              // Online checkout: park the cart so a gateway cancel/return can
              // restore it; the snapshot is dropped once payment is confirmed.
              try { localStorage.setItem(PENDING_KEY, JSON.stringify(cart)); } catch (e) {}
            } else {
              clearPending();
            }
            cart = [];
            save();
            render();
            setTimeout(function () {
              window.location.href = res.data.redirect_url || res.data.status_url;
            }, 700);
          })
          .catch(function (err) {
            note('order-message', err.message || 'خطایی در ثبت سفارش رخ داد.', false);
            submit.disabled = false;
            submit.textContent = 'ثبت سفارش';
          });
      }
    });
  }

  // ---------- reservation ----------
  var dateInput = $('reserve-date');
  if (dateInput && window.KafeYarJalali) {
    var today = new Date();
    var jToday = window.KafeYarJalali.toJalaali(
      today.getFullYear(), today.getMonth() + 1, today.getDate());
    dateInput.value = window.KafeYarJalali.format(jToday);
  }
  if ($('reserve-form')) {
    $('reserve-form').addEventListener('submit', function (e) {
      e.preventDefault();
      var rawDate = $('reserve-date').value.trim();
      var j = window.KafeYarJalali ? window.KafeYarJalali.parse(rawDate) : null;
      var payload = {
        customer_name: $('reserve-name').value.trim(),
        phone: $('reserve-phone').value.trim(),
        date: j ? window.KafeYarJalali.toISO(j) : rawDate,
        time: $('reserve-time').value,
        party_size: $('reserve-party').value,
        note: $('reserve-note').value.trim(),
        table_token: cfg.tableToken || ''
      };
      var btn = $('submit-reserve');
      btn.disabled = true;
      btn.textContent = 'در حال ارسال…';
      fetch(cfg.reserveUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
        body: JSON.stringify(payload)
      }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
        .then(function (res) {
          if (!res.ok || !res.data.ok) throw new Error(res.data.error || 'خطایی رخ داد.');
          note('reserve-message', 'درخواست رزرو شما ثبت شد و در انتظار تأیید فروشگاه است.', true);
          $('reserve-form').reset();
          if (dateInput && window.KafeYarJalali) {
            var now = new Date();
            dateInput.value = window.KafeYarJalali.format(
              window.KafeYarJalali.toJalaali(now.getFullYear(), now.getMonth() + 1, now.getDate()));
          }
        })
        .catch(function (err) { note('reserve-message', err.message || 'خطایی رخ داد.', false); })
        .then(function () {
          btn.disabled = false;
          btn.textContent = 'ارسال درخواست رزرو';
        });
    });
  }

  function currentKey(article) {
    if (!article) return '';
    var id = Number(article.dataset.id || 0);
    var variantBtn = article.querySelector('.variant-option[data-selected="1"]');
    var variantId = variantBtn ? Number(variantBtn.dataset.variantId) : 0;
    var optionIds = [];
    article.querySelectorAll('.mod-option:checked').forEach(function (input) {
      optionIds.push(Number(input.dataset.optionId));
    });
    return [id, variantId || 0, optionIds.sort(function (a, b) { return a - b; }).join(',')].join('|');
  }

  // Exposed for the card quantity stepper (menu-qty-stepper.js). Keeps all
  // cart pricing / persistence logic here instead of duplicating it.
  window.KafeyarCart = {
    get: function () { return cart; },
    mutate: function (fn) { var out = fn(cart); save(); render(); return out; },
    currentKey: currentKey,
    stockLeft: stockLeft,
    // Shared stock feedback for the card stepper and the product dialog.
    stockMessage: stockMessage,
    toast: toast
  };

  // ---------- default variant + legacy cart migration -----------------------
  // A product that ships with variants always keeps exactly one selected: its
  // first active variant (menu.html marks the common case, the fallback below
  // covers an inactive first row). This runs before render() so the cart and
  // the quantity steppers agree on a single key per configuration, and a
  // "no variant" line can never be created again.
  var migrated = false;
  document.querySelectorAll('[data-product]').forEach(function (article) {
    var group = article.querySelectorAll('.variant-option');
    if (!group.length) return;
    var sel = article.querySelector('.variant-option[data-selected="1"]');
    if (!sel) {
      sel = group[0];
      sel.dataset.selected = '1';
    }
    var delta = Number(sel.dataset.variantPrice || 0);
    if (delta) refreshCardPrice(article); // card price includes the default delta

    // Cart lines saved before this rule existed sat without a variant, which
    // desyncs the stepper key; adopt the default variant so they re-key to the
    // current configuration (server pricing stays authoritative).
    var pid = Number(article.dataset.id || 0);
    var vid = Number(sel.dataset.variantId || 0);
    if (!vid) return;
    for (var i = cart.length - 1; i >= 0; i--) {
      var line = cart[i];
      if (Number(line.id) !== pid || line.variant_id) continue;
      var optIds = (line.options || []).map(function (o) { return o.id; })
        .sort(function (a, b) { return a - b; }).join(',');
      var newKey = [pid, vid, optIds].join('|');
      var twin = cart.find(function (x) { return x.key === newKey; });
      line.price = Number(article.dataset.price || 0) + delta;
      line.variant_id = vid;
      line.variant_name = sel.textContent.trim();
      line.key = newKey;
      if (twin && twin !== line) {
        twin.qty = Math.min(50, Number(twin.qty || 0) + Number(line.qty || 0));
        cart.splice(i, 1);
      }
      migrated = true;
    }
  });
  if (migrated) save();

  render();
})();
