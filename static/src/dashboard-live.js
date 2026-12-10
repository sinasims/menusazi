/* KafeYar — one live WebSocket client for every dashboard page.
   Server frames carry the data *and* the allowed next options; the client
   only patches the DOM in place. There is deliberately no HTTP fetch/reload
   for live updates. Option capabilities are filtered with the viewer's own
   role, so a kitchen account never sees counter-only actions. */
(function () {
  'use strict';

  var cfg = window.KAFEYAR_DASHBOARD_LIVE;
  if (!cfg || !cfg.storeSlug) return;

  var SOUND_KEY = 'kafeyar_live_sound';
  var muted = localStorage.getItem(SOUND_KEY) === 'off';
  var socket = null;
  var attempts = 0;
  var toastHost = null;
  var alertHost = null;
  var audioCtx = null;

  function normalize(path) { return (path || '').replace(/\/+$/, '') || '/'; }
  var path = normalize(location.pathname);
  var isKitchenPage = !!cfg.kitchenUrl && path === normalize(cfg.kitchenUrl);
  var isOrdersListPage = path === normalize(cfg.ordersUrl);
  var isOrdersPage = isOrdersListPage || isKitchenPage;
  var isReservationsPage = path === normalize(cfg.reservationsUrl);
  var isDeliveryBoardPage = !!cfg.deliveryBoardUrl && path === normalize(cfg.deliveryBoardUrl);

  function detailOrderId() {
    var base = normalize(cfg.ordersUrl);
    if (path === base || path.indexOf(base) !== 0) return null;
    var tail = path.slice(base.length);
    return /^\d+$/.test(tail) ? tail : null;
  }
  var detailId = detailOrderId();
  var isDetailPage = !!detailId;

  /* ---------- connection badge ---------- */
  function setBadge(label, online) {
    document.querySelectorAll('#live-status').forEach(function (badge) {
      badge.textContent = label;
      badge.classList.toggle('bg-emerald-100', !!online);
      badge.classList.toggle('text-emerald-700', !!online);
      badge.classList.toggle('bg-stone-200', !online);
      badge.classList.toggle('text-stone-500', !online);
    });
  }

  /* ---------- sound alarm ---------- */
  function playChime(kind) {
    if (muted) return;
    try {
      var Audio = window.AudioContext || window.webkitAudioContext;
      if (!Audio) return;
      if (!audioCtx) audioCtx = new Audio();
      if (audioCtx.state === 'suspended') audioCtx.resume();
      var notes = kind === 'reservation' ? [659, 880, 1175] : [784, 1047];
      var start = audioCtx.currentTime;
      notes.forEach(function (freq, i) {
        var osc = audioCtx.createOscillator();
        var gain = audioCtx.createGain();
        var at = start + i * 0.16;
        osc.type = 'sine';
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, at);
        gain.gain.exponentialRampToValueAtTime(0.2, at + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.15);
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start(at);
        osc.stop(at + 0.16);
      });
    } catch (e) { /* audio is best-effort; never block the alert */ }
  }

  function paintSoundToggle() {
    var btn = document.getElementById('live-sound-toggle');
    if (!btn) return;
    btn.textContent = muted ? '🔕' : '🔔';
    btn.title = muted
      ? 'آلارم صوتی خاموش است — کلیک برای روشن کردن'
      : 'آلارم صوتی روشن است — کلیک برای خاموش کردن';
    btn.setAttribute('aria-pressed', muted ? 'false' : 'true');
  }

  document.addEventListener('click', function (e) {
    if (!e.target.closest || !e.target.closest('#live-sound-toggle')) return;
    muted = !muted;
    try { localStorage.setItem(SOUND_KEY, muted ? 'off' : 'on'); } catch (err) { /* private mode */ }
    paintSoundToggle();
    if (!muted) playChime('order');
  });
  paintSoundToggle();

  /* ---------- clickable alert stack ---------- */
  function alerts() {
    if (!alertHost) {
      alertHost = document.createElement('div');
      alertHost.id = 'kafeyar-live-alerts';
      alertHost.setAttribute('aria-live', 'polite');
      alertHost.style.cssText = 'position:fixed;top:1rem;left:1rem;z-index:9999;display:flex;' +
        'flex-direction:column;gap:.6rem;width:min(22rem,calc(100vw - 2rem));';
      document.body.appendChild(alertHost);
    }
    return alertHost;
  }

  function pushAlert(opts) {
    var el = document.createElement('div');
    el.setAttribute('role', 'alert');
    el.style.cssText = 'position:relative;cursor:pointer;border-radius:14px;padding:.85rem 2.4rem .85rem 1rem;' +
      'box-shadow:0 18px 45px -18px rgba(0,0,0,.75);color:#fff;font-size:.875rem;line-height:1.7;' +
      'border:1px solid rgba(255,255,255,.14);background:' + (opts.color || '#1c1917');

    var title = document.createElement('div');
    title.style.cssText = 'font-weight:900;font-size:.92rem;margin-bottom:.15rem;';
    title.textContent = opts.title;

    var body = document.createElement('div');
    body.textContent = opts.body;

    var hint = document.createElement('div');
    hint.style.cssText = 'margin-top:.35rem;font-size:.72rem;opacity:.78;font-weight:700;';
    hint.textContent = 'برای مشاهده کلیک کنید ←';

    var close = document.createElement('button');
    close.type = 'button';
    close.textContent = '×';
    close.setAttribute('aria-label', 'بستن اعلان');
    close.style.cssText = 'position:absolute;top:.4rem;left:.55rem;border:0;background:transparent;' +
      'color:inherit;font-size:1.25rem;line-height:1;cursor:pointer;opacity:.8;';
    close.addEventListener('click', function (ev) {
      ev.stopPropagation();
      if (el.parentNode) el.parentNode.removeChild(el);
    });

    el.appendChild(title);
    el.appendChild(body);
    el.appendChild(hint);
    el.appendChild(close);
    el.addEventListener('click', function () { window.location.href = opts.url; });

    var host = alerts();
    host.appendChild(el);
    while (host.children.length > 3) host.removeChild(host.firstChild);
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 12000);
  }

  /* ---------- toast ---------- */
  function toast(message) {
    if (!toastHost) {
      toastHost = document.createElement('div');
      toastHost.setAttribute('role', 'status');
      toastHost.style.cssText = 'position:fixed;left:1rem;bottom:1rem;z-index:9998;' +
        'max-width:min(22rem,calc(100vw - 2rem));padding:.85rem 1.1rem;border-radius:14px;' +
        'background:#1c1917;color:#fafaf9;font-weight:700;font-size:.875rem;' +
        'box-shadow:0 18px 45px -18px rgba(0,0,0,.8)';
      document.body.appendChild(toastHost);
    }
    toastHost.textContent = message;
    toastHost.style.display = '';
    if (toastHost._timer) clearTimeout(toastHost._timer);
    toastHost._timer = setTimeout(function () { toastHost.style.display = 'none'; }, 5000);
  }

  /* ---------- DOM helpers — no HTTP requests ---------- */
  function nodesWith(attr, value) {
    return Array.prototype.filter.call(document.querySelectorAll('[' + attr + ']'), function (el) {
      return String(el.getAttribute(attr)) === String(value);
    });
  }

  function param(name) {
    try { return new URLSearchParams(location.search).get(name) || ''; } catch (e) { return ''; }
  }

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    if (match) return decodeURIComponent(match[1]);
    var input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : '';
  }

  function hidden(name, value) {
    var input = document.createElement('input');
    input.type = 'hidden';
    input.name = name;
    input.value = value === undefined || value === null ? '' : String(value);
    return input;
  }

  function fieldInput(name, value, placeholder) {
    var input = document.createElement('input');
    input.name = name;
    input.className = 'input';
    input.value = value || '';
    if (placeholder) input.placeholder = placeholder;
    return input;
  }

  function makeSelect(name, options, selected, className) {
    var select = document.createElement('select');
    select.name = name;
    select.className = className || 'input w-auto py-1.5 text-xs';
    (options || []).forEach(function (option) {
      var el = document.createElement('option');
      el.value = option.value;
      el.textContent = option.label || option.value;
      if (String(option.value) === String(selected)) el.selected = true;
      select.appendChild(el);
    });
    return select;
  }

  function submitButton(text, className) {
    var button = document.createElement('button');
    button.type = 'submit';
    button.className = className || 'btn-ghost px-2 py-1 text-[11px]';
    button.textContent = text;
    return button;
  }

  function makeForm(action, fields, className) {
    var form = document.createElement('form');
    form.method = 'post';
    if (action) form.action = action;
    form.className = className || 'mt-2 flex items-center gap-1';
    form.appendChild(hidden('csrfmiddlewaretoken', csrfToken()));
    (fields || []).forEach(function (field) { if (field) form.appendChild(field); });
    return form;
  }

  function replaceForm(container, kind, form) {
    if (!container) return;
    var old = container.querySelector('[data-live-form="' + kind + '"]');
    var host = old && old.parentNode ? old.parentNode : container;
    if (old && old.parentNode) old.parentNode.removeChild(old);
    if (form) host.appendChild(form);
  }

  function detailUrl(template, id) {
    return String(template || '').replace('/0/', '/' + id + '/');
  }

  /* ---------- capability-aware options ---------- */
  function optionAllowed(option, current) {
    if (!option) return false;
    // The current state is always offered so a select never becomes empty.
    if (String(option.value) === String(current)) return true;
    var capability = option.capability || 'orders.status';
    if (capability === 'orders.kitchen_status') return !!cfg.canKitchenStatus;
    if (capability === 'payments.manage') return !!cfg.canManagePayment;
    if (capability === 'delivery.manage') return !!cfg.canManageDelivery;
    if (capability === 'reservations.manage') return !!cfg.canManageReservations;
    return !!cfg.canSetStatus;
  }

  function allowedOptions(options, current) {
    return (options || []).filter(function (option) {
      return optionAllowed(option, current);
    });
  }

  function courierOptions(patch) {
    return (patch.couriers || []).map(function (courier) {
      return { value: courier.id, label: courier.name };
    });
  }

  var TONE_CLASSES = [
    'bg-emerald-100', 'text-emerald-700', 'bg-red-100', 'text-red-700',
    'bg-coffee-100', 'text-coffee-800', 'bg-stone-100', 'text-stone-500',
    'bg-amber-100', 'text-amber-800', 'bg-amber-50'
  ];

  function toneFor(value) {
    if (value === 'paid' || value === 'delivered' || value === 'confirmed' ||
        value === 'accepted' || value === 'ready' || value === 'picked_up' ||
        value === 'in_transit') return 'emerald';
    if (value === 'refunded' || value === 'rejected' || value === 'cancelled' ||
        value === 'failed') return 'red';
    if (value === 'assigned' || value === 'preparing' || value === 'awaiting_acceptance' ||
        value === 'pending_assignment' || value === 'pending') return 'amber';
    return 'coffee';
  }

  function setTone(el, tone) {
    if (!el) return;
    TONE_CLASSES.forEach(function (cls) { el.classList.remove(cls); });
    if (tone === 'emerald') {
      el.classList.add('bg-emerald-100', 'text-emerald-700');
    } else if (tone === 'red') {
      el.classList.add('bg-red-100', 'text-red-700');
    } else if (tone === 'amber') {
      el.classList.add('bg-amber-100', 'text-amber-800');
    } else if (tone === 'stone') {
      el.classList.add('bg-stone-100', 'text-stone-500');
    } else {
      el.classList.add('bg-coffee-100', 'text-coffee-800');
    }
  }

  function makeBadge(label, tone) {
    var badge = document.createElement('span');
    badge.className = 'badge';
    setTone(badge, tone);
    badge.textContent = label || '';
    return badge;
  }

  function setBadgeLabel(el, label, tone) {
    if (!el) return;
    el.textContent = label || '';
    setTone(el, tone);
  }

  var KITCHEN_STATUSES = ['awaiting_acceptance', 'accepted', 'preparing', 'ready'];

  function visibleOnPage(patch) {
    if (!patch || !patch.status) return true;
    if (isKitchenPage) return KITCHEN_STATUSES.indexOf(patch.status) !== -1;
    var filter = param('status');
    return !filter || String(patch.status) === filter;
  }

  function paymentLabel(patch) {
    if (patch.payment_status_label) return patch.payment_status_label;
    if (patch.payment_status === 'paid') return 'پرداخت شده';
    if (patch.payment_status === 'refunded') return 'بازپرداخت شده';
    return 'پرداخت نشده';
  }

  function statusLabel(patch) { return patch.status_label || patch.status || ''; }
  function deliveryLabel(patch) { return patch.delivery_status_label || patch.delivery_status || ''; }

  function setOrderPaymentView(view, patch) {
    if (!view) return;
    view.textContent = '';
    view.appendChild(makeBadge(
      paymentLabel(patch),
      patch.payment_status === 'paid' ? 'emerald' :
        patch.payment_status === 'refunded' ? 'red' : 'stone'
    ));
    var method = document.createElement('span');
    method.className = 'mt-1 block text-[10px] muted text-stone-400';
    method.textContent = patch.payment_method_label || '';
    view.appendChild(method);
  }

  function setOrderStatusView(view, patch) {
    if (!view) return;
    view.textContent = '';
    view.appendChild(makeBadge(statusLabel(patch), toneFor(patch.status)));
  }

  function ensureDeliveryView(row) {
    var view = row.querySelector('[data-order-delivery-view]');
    if (view) return view;
    var cell = row.cells && row.cells[2];
    if (!cell) return null;
    view = document.createElement('span');
    view.setAttribute('data-order-delivery-view', '');
    view.className = 'mt-1 block text-[10px] muted text-stone-400';
    cell.appendChild(view);
    return view;
  }

  function appendCell(row, className, text, ltr) {
    var td = document.createElement('td');
    td.className = className;
    if (ltr) td.setAttribute('dir', 'ltr');
    td.textContent = text === undefined || text === null ? '' : String(text);
    row.appendChild(td);
    return td;
  }

  function removeEmpty(container, selector) {
    var empty = container && container.querySelector(selector);
    if (empty && empty.parentNode) empty.parentNode.removeChild(empty);
  }

  /* ---------- form rebuilding — options arrive inside the WS frame ---------- */
  function listStatusForm(patch) {
    if (!cfg.canSetStatus && !cfg.canKitchenStatus) return null;
    var options = allowedOptions(patch.status_options, patch.status);
    if (!options.length) return null;
    var form = makeForm(cfg.ordersUrl, [
      hidden('form', 'status'),
      hidden('order_id', patch.order_id),
      hidden('back', param('status')),
      hidden('page', param('page')),
      makeSelect('status-' + patch.order_id + '-status', options, patch.status),
      submitButton('ثبت')
    ]);
    form.setAttribute('data-live-form', 'status');
    return form;
  }

  function listPaymentForm(patch) {
    var options = allowedOptions(patch.payment_options, patch.payment_status);
    if (!cfg.canManagePayment || !options.length) return null;
    var form = makeForm(cfg.ordersUrl, [
      hidden('form', 'payment'),
      hidden('order_id', patch.order_id),
      hidden('back', param('status')),
      hidden('page', param('page')),
      makeSelect('payment-' + patch.order_id + '-payment_status', options, patch.payment_status),
      submitButton('ثبت')
    ]);
    form.setAttribute('data-live-form', 'payment');
    return form;
  }

  function listAssignForm(patch) {
    var options = courierOptions(patch);
    if (!cfg.canManageDelivery || !patch.assignable || !options.length) return null;
    var form = makeForm(cfg.ordersUrl, [
      hidden('form', 'assign'),
      hidden('order_id', patch.order_id),
      hidden('back', param('status')),
      hidden('page', param('page')),
      makeSelect('assign-' + patch.order_id + '-courier', options, ''),
      submitButton('تعیین پیک')
    ]);
    form.setAttribute('data-live-form', 'assign');
    return form;
  }

  function rebuildListForms(row, patch) {
    if (!isOrdersListPage) return;
    replaceForm(row.cells && row.cells[4], 'payment', listPaymentForm(patch));
    replaceForm(row.cells && row.cells[5], 'status', listStatusForm(patch));
    replaceForm(row.cells && row.cells[2], 'assign', listAssignForm(patch));
  }

  function existingNote(host, kind) {
    var old = host && host.querySelector('[data-live-form="' + kind + '"]');
    var input = old && old.querySelector('input[name="note"]');
    return input ? input.value : '';
  }

  function detailPaymentForm(patch, note) {
    var options = allowedOptions(patch.payment_options, patch.payment_status);
    if (!cfg.canManagePayment || !options.length) return null;
    var form = makeForm(detailUrl(cfg.paymentUrl, patch.order_id), [
      makeSelect('payment_status', options, patch.payment_status, 'input'),
      fieldInput('note', note, 'یادداشت (اختیاری)'),
      submitButton('ذخیره پرداخت', 'btn-primary w-full')
    ], 'mt-4 space-y-3 border-t border-stone-200 pt-4 dark:border-stone-700');
    form.setAttribute('data-live-form', 'payment');
    return form;
  }

  function detailStatusForm(patch, note) {
    if (!cfg.canSetStatus && !cfg.canKitchenStatus) return null;
    var options = allowedOptions(patch.status_options, patch.status);
    if (!options.length) return null;
    var form = makeForm(detailUrl(cfg.statusUrl, patch.order_id), [
      makeSelect('status', options, patch.status, 'input'),
      fieldInput('note', note, 'یادداشت (اختیاری)'),
      submitButton('ذخیره وضعیت', 'btn-primary w-full')
    ], 'mt-4 space-y-3');
    form.setAttribute('data-live-form', 'status');
    return form;
  }

  function rebuildDetailForms(patch) {
    ['payment', 'status'].forEach(function (kind) {
      var old = document.querySelector('[data-live-form="' + kind + '"]');
      if (!old || !old.parentNode) return;
      var host = old.parentNode;
      var note = existingNote(host, kind);
      var form = kind === 'payment'
        ? detailPaymentForm(patch, note)
        : detailStatusForm(patch, note);
      replaceForm(host, kind, form);
    });
  }

  function rebuildKitchenChips(card, patch) {
    var chips = card.querySelector('[data-order-chips]');
    if (!chips) return;
    chips.textContent = '';
    if (patch.order_type_label) {
      var type = document.createElement('span');
      type.className = 'badge bg-coffee-100 text-coffee-800';
      type.textContent = patch.order_type_label;
      chips.appendChild(type);
    }
    if (patch.table_name) {
      var table = document.createElement('span');
      table.className = 'badge bg-stone-100 text-stone-600';
      table.textContent = '🪑 ' + patch.table_name;
      chips.appendChild(table);
    }
    if (patch.payment_status === 'paid') {
      var paid = document.createElement('span');
      paid.className = 'badge bg-emerald-100 text-emerald-700';
      paid.textContent = 'پرداخت شده';
      chips.appendChild(paid);
    }
  }

  function rebuildKitchenActions(card, patch) {
    var host = card.querySelector('[data-order-actions]');
    if (!host) return;
    host.textContent = '';
    if (cfg.canSetStatus || cfg.canKitchenStatus) {
      allowedOptions(patch.status_options, patch.status).forEach(function (option) {
        if (String(option.value) === String(patch.status)) return;
        var form = document.createElement('form');
        form.method = 'post';
        form.action = detailUrl(cfg.statusUrl, patch.order_id);
        form.appendChild(hidden('csrfmiddlewaretoken', csrfToken()));
        form.appendChild(hidden('status', option.value));
        form.appendChild(hidden('back', cfg.kitchenUrl));
        form.appendChild(submitButton(option.label || option.value, 'btn-primary text-xs'));
        host.appendChild(form);
      });
    }
    var link = document.createElement('a');
    link.href = detailUrl(cfg.statusUrl, patch.order_id).replace(/\/status\/$/, '/receipt/');
    link.target = '_blank';
    link.className = 'btn-ghost text-xs';
    link.textContent = '🧾 فیش';
    host.appendChild(link);
  }

  function rebuildReservationForm(row, patch) {
    var old = row.querySelector('[data-live-form="status"]');
    var host = old ? old.parentNode : (row.cells && row.cells[6]);
    if (!host) return;
    if (old && old.parentNode) old.parentNode.removeChild(old);
    if (!cfg.canManageReservations) return;
    var options = allowedOptions(patch.status_options, patch.status);
    if (!options.length) return;
    var form = makeForm(detailUrl(cfg.reservationStatusUrl, patch.reservation_id), [
      makeSelect('status', options, patch.status, 'input w-auto py-1 text-[11px]'),
      submitButton('ذخیره', 'btn-outline px-2 py-1 text-[11px]')
    ], 'flex items-center gap-1');
    form.setAttribute('data-live-form', 'status');
    host.appendChild(form);
  }

  function boardAssignForm(patch) {
    var options = courierOptions(patch);
    if (!cfg.canManageDelivery || !patch.dispatch_ready || !options.length) return null;
    var form = makeForm('', [
      hidden('form', 'assign'),
      hidden('order_id', patch.order_id),
      makeSelect('assign-' + patch.order_id + '-courier', options, '', 'input'),
      fieldInput('assign-' + patch.order_id + '-note', '', 'توضیحات (اختیاری)'),
      submitButton('ثبت پیک', 'btn-primary w-full text-xs')
    ], 'space-y-2');
    form.setAttribute('data-live-form', 'assign');
    return form;
  }

  function boardStatusForm(patch) {
    var options = allowedOptions(patch.delivery_options, '');
    if (!cfg.canManageDelivery || !patch.dispatch_ready || !patch.delivery_status || !options.length) {
      return null;
    }
    var form = makeForm('', [
      hidden('form', 'status'),
      hidden('order_id', patch.order_id),
      makeSelect('status-' + patch.order_id + '-status', options, '', 'input'),
      fieldInput('status-' + patch.order_id + '-note', '', 'توضیحات (اختیاری)'),
      submitButton('بهروزرسانی وضعیت', 'btn-outline w-full text-xs')
    ], 'space-y-2');
    form.setAttribute('data-live-form', 'delivery-status');
    return form;
  }

  function patchDeliveryBoard(card, patch) {
    var badge = card.querySelector('[data-order-delivery-view]');
    if (badge) {
      badge.textContent = patch.delivery_status_label || 'در انتظار تعیین پیک';
      setTone(badge, toneFor(patch.delivery_status || 'pending_assignment'));
    }
    var statusView = card.querySelector('[data-order-status]');
    if (statusView) statusView.textContent = statusLabel(patch);
    var courierView = card.querySelector('[data-order-courier-view]');
    if (courierView) {
      var name = patch.courier_name || patch.courier || '';
      courierView.textContent = name ? 'پیک: ' + name : 'پیکی تعیین نشده است';
    }
    replaceForm(card, 'assign', boardAssignForm(patch));
    replaceForm(card, 'delivery-status', boardStatusForm(patch));
    var hint = card.querySelector('[data-order-dispatch-hint]');
    if (hint) hint.hidden = !!patch.dispatch_ready;
  }

  /* ---------- row creation (catch-up / brand-new records) ---------- */
  function createOrderRow(patch) {
    var tbody = document.getElementById('orders-rows');
    if (!tbody) return null;
    removeEmpty(tbody, 'tr:not([data-order-id])');
    var tr = document.createElement('tr');
    tr.setAttribute('data-order-id', patch.order_id);
    tr.className = 'hover:bg-stone-50 dark:hover:bg-stone-900/60';
    appendCell(tr, 'table-td font-black', patch.order_no || '', true);

    var customerCell = document.createElement('td');
    customerCell.className = 'table-td';
    customerCell.setAttribute('data-order-customer', '');
    var customerName = document.createElement('p');
    customerName.className = 'font-bold';
    customerName.textContent = patch.customer_name || '—';
    var customerPhone = document.createElement('p');
    customerPhone.className = 'text-[11px] muted text-stone-400';
    customerPhone.setAttribute('dir', 'ltr');
    customerPhone.textContent = patch.phone || '';
    customerCell.appendChild(customerName);
    customerCell.appendChild(customerPhone);
    tr.appendChild(customerCell);

    var typeCell = document.createElement('td');
    typeCell.className = 'table-td text-xs';
    typeCell.setAttribute('data-order-type', '');
    typeCell.textContent = patch.order_type_label || 'سفارش';
    tr.appendChild(typeCell);

    var totalCell = document.createElement('td');
    totalCell.className = 'table-td font-black';
    totalCell.setAttribute('data-order-total', '');
    totalCell.textContent = faInt(patch.total) + ' تومان';
    tr.appendChild(totalCell);

    var paymentCell = document.createElement('td');
    paymentCell.className = 'table-td text-xs';
    var paymentView = document.createElement('span');
    paymentView.setAttribute('data-order-payment-view', '');
    paymentCell.appendChild(paymentView);
    tr.appendChild(paymentCell);

    var statusCell = document.createElement('td');
    statusCell.className = 'table-td text-xs';
    var statusView = document.createElement('span');
    statusView.setAttribute('data-order-status-view', '');
    statusCell.appendChild(statusView);
    tr.appendChild(statusCell);

    var timeCell = document.createElement('td');
    timeCell.className = 'table-td text-[11px] muted text-stone-400';
    timeCell.setAttribute('data-order-created', '');
    var dateSpan = document.createElement('span');
    dateSpan.textContent = patch.created_at_jalali || '—';
    var timeSpan = document.createElement('span');
    timeSpan.className = 'block';
    timeSpan.textContent = patch.created_at_time || '';
    timeCell.appendChild(dateSpan);
    timeCell.appendChild(timeSpan);
    tr.appendChild(timeCell);

    var actionCell = document.createElement('td');
    actionCell.className = 'table-td';
    var actions = document.createElement('div');
    actions.className = 'flex flex-wrap items-center gap-2 text-xs font-black';
    var baseOrders = String(cfg.ordersUrl || '').replace(/\/$/, '');
    var link = document.createElement('a');
    link.href = baseOrders + '/' + patch.order_id + '/';
    link.className = 'brand-text';
    link.textContent = 'جزئیات ←';
    var receipt = document.createElement('a');
    receipt.href = baseOrders + '/' + patch.order_id + '/receipt/?paper=80&autoprint=1';
    receipt.target = '_blank';
    receipt.className = 'text-stone-500 hover:text-coffee-800';
    receipt.title = 'چاپ فیش حرارتی ۸۰ میلیمتر';
    receipt.textContent = '🖨 چاپ';
    actions.appendChild(link);
    actions.appendChild(receipt);
    actionCell.appendChild(actions);
    tr.appendChild(actionCell);

    tbody.insertBefore(tr, tbody.firstChild);
    return tr;
  }

  function faInt(value) {
    var s = String(Math.round(Number(value || 0)));
    return s.replace(/\d/g, function (d) { return '۰۱۲۳۴۵۶۷۸۹'[d]; }).replace(/\B(?=(\d{3})+(?!\d))/g, '٬');
  }

  function rebuildKitchenItems(card, patch) {
    var list = card.querySelector('[data-order-items]');
    if (!list) {
      list = document.createElement('ul');
      list.setAttribute('data-order-items', '');
      list.className = 'mt-3 space-y-2 text-sm';
      var footer = card.querySelector('[data-order-actions]');
      if (footer && footer.parentNode) footer.parentNode.insertBefore(list, footer);
      else card.appendChild(list);
    }
    list.textContent = '';
    (patch.items || []).forEach(function (item) {
      var li = document.createElement('li');
      li.className = 'flex items-start justify-between gap-2';
      var left = document.createElement('span');
      var qty = document.createElement('b');
      qty.className = 'font-black';
      qty.textContent = faInt(item.quantity) + '×';
      left.appendChild(qty);
      left.appendChild(document.createTextNode(' ' + (item.name || '')));
      if (item.options) {
        var opt = document.createElement('span');
        opt.className = 'block text-[11px] muted text-stone-400';
        opt.textContent = item.options;
        left.appendChild(opt);
      }
      var amount = document.createElement('span');
      amount.className = 'font-black';
      amount.textContent = faInt(item.line_total);
      li.appendChild(left);
      li.appendChild(amount);
      list.appendChild(li);
    });
  }

  function createKitchenCard(patch) {
    var grid = document.getElementById('kitchen-orders-grid');
    if (!grid) return null;
    removeEmpty(grid, '.col-span-full');
    var article = document.createElement('article');
    article.setAttribute('data-order-id', patch.order_id);
    article.className = 'card p-4';
    var header = document.createElement('header');
    header.className = 'flex items-start justify-between gap-2 border-b border-stone-100 pb-3';
    var titleWrap = document.createElement('div');
    var title = document.createElement('p');
    title.className = 'font-black text-lg';
    title.setAttribute('dir', 'ltr');
    title.textContent = patch.order_no || '';
    titleWrap.appendChild(title);
    var meta = document.createElement('p');
    meta.className = 'text-[11px] muted text-stone-400';
    meta.setAttribute('data-order-created', '');
    var created = [patch.created_at_jalali, patch.created_at_time].filter(Boolean).join(' · ');
    meta.textContent = created;
    titleWrap.appendChild(meta);
    var side = document.createElement('div');
    side.className = 'text-left';
    var status = document.createElement('p');
    status.setAttribute('data-order-status', '');
    status.className = 'mt-1 text-[11px] muted text-stone-400';
    status.textContent = statusLabel(patch);
    side.appendChild(status);
    header.appendChild(titleWrap);
    header.appendChild(side);
    article.appendChild(header);

    var chips = document.createElement('div');
    chips.className = 'mt-3 flex flex-wrap gap-2 text-xs';
    chips.setAttribute('data-order-chips', '');
    article.appendChild(chips);

    var total = document.createElement('p');
    total.className = 'mt-3 text-sm font-black';
    total.setAttribute('data-order-total', '');
    total.textContent = faInt(patch.total) + ' تومان';
    article.appendChild(total);

    var items = document.createElement('ul');
    items.setAttribute('data-order-items', '');
    items.className = 'mt-3 space-y-2 text-sm';
    article.appendChild(items);

    var footer = document.createElement('footer');
    footer.setAttribute('data-order-actions', '');
    footer.className = 'mt-4 flex flex-wrap items-center gap-2 border-t border-stone-100 pt-3';
    article.appendChild(footer);

    grid.insertBefore(article, grid.firstChild);
    rebuildKitchenItems(article, patch);
    rebuildKitchenChips(article, patch);
    return article;
  }

  function applyOrderPatch(patch, opts) {
    if (!patch || !patch.order_id) return false;
    var create = !!(opts && opts.create);
    var seen = false;

    nodesWith('data-order-id', patch.order_id).forEach(function (row) {
      seen = true;
      if (row.tagName === 'TR') {
        var customer = row.querySelector('[data-order-customer]');
        if (customer) {
          var pTags = customer.querySelectorAll('p');
          if (pTags[0]) pTags[0].textContent = patch.customer_name || '—';
          if (pTags[1]) pTags[1].textContent = patch.phone || '';
        }
        var typeCell = row.querySelector('[data-order-type]');
        if (typeCell) typeCell.textContent = patch.order_type_label || 'سفارش';
        var total = row.querySelector('[data-order-total]');
        if (total) total.textContent = faInt(patch.total) + ' تومان';
        var created = row.querySelector('[data-order-created]');
        if (created) {
          var spans = created.querySelectorAll('span');
          if (spans.length >= 2) {
            spans[0].textContent = patch.created_at_jalali || '—';
            spans[1].textContent = patch.created_at_time || '';
          } else if (spans.length === 1) {
            if (created.firstChild && created.firstChild.nodeType === 3) {
              created.firstChild.textContent = (patch.created_at_jalali || '—') + ' ';
            } else {
              created.insertBefore(document.createTextNode((patch.created_at_jalali || '—') + ' '), created.firstChild);
            }
            spans[0].textContent = patch.created_at_time || '';
          } else {
            created.textContent = [patch.created_at_jalali, patch.created_at_time].filter(Boolean).join(' ');
          }
        }
        setOrderPaymentView(row.querySelector('[data-order-payment-view]'), patch);
        setOrderStatusView(row.querySelector('[data-order-status-view]'), patch);
        if (patch.delivery_status || row.querySelector('[data-order-delivery-view]')) {
          var deliveryView = ensureDeliveryView(row);
          if (deliveryView) deliveryView.textContent = deliveryLabel(patch);
        }
        row.style.display = visibleOnPage(patch) ? '' : 'none';
        rebuildListForms(row, patch);
        return;
      }
      if (row.querySelector('[data-order-actions]')) {
        var kitchenStatus = row.querySelector('[data-order-status]');
        if (kitchenStatus) kitchenStatus.textContent = statusLabel(patch);
        var total = row.querySelector('[data-order-total]');
        if (total) total.textContent = faInt(patch.total) + ' تومان';
        var created = row.querySelector('[data-order-created]');
        if (created) created.textContent = [patch.created_at_jalali, patch.created_at_time].filter(Boolean).join(' · ');
        rebuildKitchenChips(row, patch);
        rebuildKitchenItems(row, patch);
        rebuildKitchenActions(row, patch);
        row.style.display = visibleOnPage(patch) ? '' : 'none';
        return;
      }
      if (row.querySelector('[data-order-delivery-view]')) {
        patchDeliveryBoard(row, patch);
      }
    });

    if (isDetailPage) {
      var statusBadge = document.querySelector('[data-order-status]');
      setBadgeLabel(statusBadge, statusLabel(patch), toneFor(patch.status));
      var paymentBadge = document.querySelector('[data-order-payment-status]');
      setBadgeLabel(paymentBadge, paymentLabel(patch),
        patch.payment_status === 'paid' ? 'emerald' :
          patch.payment_status === 'refunded' ? 'red' : 'stone');
      if (patch.delivery_status) {
        var empty = document.querySelector('[data-order-delivery-empty]');
        if (empty) empty.hidden = true;
        var deliveryBadge = document.querySelector('[data-order-delivery-status]');
        if (deliveryBadge) deliveryBadge.hidden = false;
        setBadgeLabel(deliveryBadge, deliveryLabel(patch), toneFor(patch.delivery_status));
        var courierView = document.querySelector('[data-order-courier-view]');
        if (courierView) {
          courierView.hidden = false;
          courierView.textContent = patch.courier_name || patch.courier || '—';
        }
      }
      rebuildDetailForms(patch);
      seen = true;
    }

    if (!seen && create && !isDetailPage) {
      var row = isKitchenPage ? createKitchenCard(patch) : createOrderRow(patch);
      if (row && !visibleOnPage(patch)) row.style.display = 'none';
      if (row && isKitchenPage) rebuildKitchenActions(row, patch);
      if (row && isOrdersListPage) rebuildListForms(row, patch);
    }
    return seen;
  }

  function jalaliDate(iso) {
    if (!iso || !window.KafeYarJalali) return iso || '';
    var parts = String(iso).split('-');
    if (parts.length !== 3) return iso;
    var j = window.KafeYarJalali.toJalaali(Number(parts[0]), Number(parts[1]), Number(parts[2]));
    return window.KafeYarJalali.format(j);
  }

  function createReservationRow(patch) {
    var tbody = document.getElementById('reservations-rows');
    if (!tbody) return null;
    removeEmpty(tbody, 'tr:not([data-reservation-id])');
    var tr = document.createElement('tr');
    tr.setAttribute('data-reservation-id', patch.reservation_id);
    appendCell(tr, 'table-td', patch.customer_name || 'مشتری');
    appendCell(tr, 'table-td text-xs',
      jalaliDate(patch.reserve_date) + ' ' + (patch.reserve_time || ''));
    appendCell(tr, 'table-td text-xs', (patch.party_size || '') + ' نفر');
    appendCell(tr, 'table-td text-xs', patch.table_name || '—');
    appendCell(tr, 'table-td text-xs muted text-stone-500', '—');
    var statusCell = document.createElement('td');
    statusCell.className = 'table-td';
    var status = document.createElement('span');
    status.setAttribute('data-reservation-status', '');
    statusCell.appendChild(status);
    tr.appendChild(statusCell);
    appendCell(tr, 'table-td', '—');
    tbody.insertBefore(tr, tbody.firstChild);
    return tr;
  }

  function applyReservationPatch(patch, opts) {
    if (!patch || !patch.reservation_id) return false;
    var create = !!(opts && opts.create);
    var seen = false;
    nodesWith('data-reservation-id', patch.reservation_id).forEach(function (row) {
      seen = true;
      setBadgeLabel(row.querySelector('[data-reservation-status]'),
        patch.status_label || patch.status || '', toneFor(patch.status));
      var filter = param('status');
      row.style.display = !filter || String(patch.status) === filter ? '' : 'none';
      if (isReservationsPage) rebuildReservationForm(row, patch);
    });
    if (!seen && create) {
      var row = createReservationRow(patch);
      if (row) rebuildReservationForm(row, patch);
    }
    return seen;
  }

  /* ---------- events ---------- */
  function handleEvent(data) {
    if (!data || typeof data.type !== 'string') return;
    var type = data.type;
    if (type === 'live.connected' || type === 'pong') return;

    if (type === 'live.snapshot') {
      (data.orders || []).forEach(function (patch) {
        if (!isDetailPage || String(patch.order_id) === detailId) {
          applyOrderPatch(patch, { create: true });
        }
      });
      (data.reservations || []).forEach(function (patch) {
        applyReservationPatch(patch, { create: true });
      });
      return;
    }

    // A detail page only follows its own order.
    if (isDetailPage && data.order_id && String(data.order_id) !== detailId) return;

    if (type === 'order.created') {
      playChime('order');
      pushAlert({
        title: '🧾 سفارش جدید',
        body: 'سفارش ' + (data.order_no || '') + ' ثبت شد.',
        url: cfg.ordersUrl,
        color: '#14532d'
      });
      toast('سفارش جدید ' + (data.order_no || '') + ' ثبت شد.');
      applyOrderPatch(data, { create: true });
      return;
    }

    if (type === 'reservation.created') {
      playChime('reservation');
      pushAlert({
        title: '🗓 درخواست رزرو میز',
        body: (data.customer_name || 'مشتری') + ' · ' + (data.party_size || '') + ' نفر · ' +
          jalaliDate(data.reserve_date) + ' ' + (data.reserve_time || ''),
        url: cfg.reservationsUrl,
        color: '#78350f'
      });
      toast('درخواست رزرو جدید ثبت شد.');
      applyReservationPatch(data, { create: true });
      return;
    }

    if (type === 'payment.status_changed') {
      playChime('order');
      toast('وضعیت پرداخت سفارش ' + (data.order_no || '') +
        ' به «' + paymentLabel(data) + '» تغییر کرد.');
      applyOrderPatch(data);
    } else if (type === 'payment.confirmed') {
      toast('پرداخت سفارش ' + (data.order_no || '') + ' تأیید شد.');
      applyOrderPatch(data);
    } else if (type === 'order.status_changed') {
      toast('وضعیت سفارش ' + (data.order_no || '') +
        ' به «' + statusLabel(data) + '» تغییر کرد.');
      applyOrderPatch(data);
    } else if (type === 'order.delivery_assigned') {
      toast('پیک سفارش ' + (data.order_no || '') + ' تعیین شد.');
      applyOrderPatch(data);
    } else if (type === 'order.delivery_status_changed') {
      toast('وضعیت تحویل سفارش ' + (data.order_no || '') +
        ' به «' + deliveryLabel(data) + '» تغییر کرد.');
      applyOrderPatch(data);
    } else if (type === 'reservation.status_changed') {
      toast('وضعیت رزرو به «' + (data.status_label || data.status || '') + '» تغییر کرد.');
      applyReservationPatch(data);
    }
  }

  /* ---------- socket lifecycle ---------- */
  function connect() {
    var scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    var url = scheme + '//' + window.location.host +
      '/ws/store/' + encodeURIComponent(cfg.storeSlug) + '/orders/';
    try {
      socket = new WebSocket(url);
    } catch (e) {
      setBadge('آفلاین', false);
      setTimeout(connect, 2000);
      return;
    }

    socket.onopen = function () {
      attempts = 0;
      setBadge('زنده', true);
      // The server sends live.snapshot on every connect: missed events are
      // caught up over the same socket, without any HTTP request.
    };
    socket.onmessage = function (event) {
      try { handleEvent(JSON.parse(event.data)); } catch (e) { /* ignore bad frame */ }
    };
    socket.onerror = function () { /* onclose handles retry */ };
    socket.onclose = function () {
      socket = null;
      attempts += 1;
      setBadge('آفلاین', false);
      var delay = Math.min(30000, 1000 * Math.pow(2, Math.min(attempts, 5)));
      setTimeout(connect, delay);
    };
  }

  setBadge('در حال اتصال…', false);
  connect();

  // Small test hook used by the e2e checks (no production behaviour).
  window.KafeyarLiveDebug = {
    event: handleEvent,
    applyOrder: applyOrderPatch,
    applyReservation: applyReservationPatch,
    isMuted: function () { return muted; }
  };
})();

