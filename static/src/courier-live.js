/* KafeYar — live courier assignments. One private WebSocket per courier
   profile; frames carry the data and the client patches only this courier's
   cards. No HTTP fetch/reload is used for live updates. */
(function () {
  'use strict';

  var cfg = window.KAFEYAR_COURIER_LIVE;
  if (!cfg || !cfg.storeSlug) return;

  var socket = null;
  var attempts = 0;
  var toastHost = null;
  var audioCtx = null;
  var muted = false;
  try { muted = localStorage.getItem('kafeyar_live_sound') === 'off'; } catch (e) { /* private mode */ }

  function setBadge(label, online) {
    var badge = document.getElementById('courier-live-status');
    if (!badge) return;
    badge.textContent = label;
    badge.classList.toggle('bg-emerald-100', !!online);
    badge.classList.toggle('text-emerald-700', !!online);
    badge.classList.toggle('bg-stone-200', !online);
    badge.classList.toggle('text-stone-500', !online);
  }

  function chime() {
    if (muted) return;
    try {
      var Audio = window.AudioContext || window.webkitAudioContext;
      if (!Audio) return;
      if (!audioCtx) audioCtx = new Audio();
      if (audioCtx.state === 'suspended') audioCtx.resume();
      [784, 1047].forEach(function (freq, i) {
        var osc = audioCtx.createOscillator();
        var gain = audioCtx.createGain();
        var at = audioCtx.currentTime + i * 0.16;
        osc.type = 'sine';
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, at);
        gain.gain.exponentialRampToValueAtTime(0.18, at + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.15);
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start(at);
        osc.stop(at + 0.16);
      });
    } catch (e) { /* audio is best-effort */ }
  }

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

  var TONE_CLASSES = [
    'bg-emerald-100', 'text-emerald-700', 'bg-red-100', 'text-red-700',
    'bg-amber-50', 'text-amber-800', 'bg-coffee-100', 'text-coffee-800'
  ];

  function toneFor(status) {
    if (status === 'delivered') return 'emerald';
    if (status === 'failed' || status === 'cancelled') return 'red';
    if (status === 'picked_up' || status === 'in_transit' || status === 'assigned') return 'amber';
    return 'coffee';
  }

  function setTone(el, tone) {
    TONE_CLASSES.forEach(function (cls) { el.classList.remove(cls); });
    if (tone === 'emerald') el.classList.add('bg-emerald-100', 'text-emerald-700');
    else if (tone === 'red') el.classList.add('bg-red-100', 'text-red-700');
    else if (tone === 'amber') el.classList.add('bg-amber-50', 'text-amber-800');
    else el.classList.add('bg-coffee-100', 'text-coffee-800');
  }

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    if (match) return decodeURIComponent(match[1]);
    var input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : '';
  }

  function replaceActions(host, patch) {
    if (!host) return;
    host.textContent = '';
    var options = patch.options || [];
    if (!options.length) {
      var done = document.createElement('p');
      done.className = 'mt-4 text-sm font-bold text-stone-500';
      done.textContent = 'این سفارش به وضعیت نهایی رسید.';
      host.appendChild(done);
      return;
    }
    var form = document.createElement('form');
    form.method = 'post';
    form.className = 'mt-4 flex flex-wrap gap-2';
    var token = document.createElement('input');
    token.type = 'hidden';
    token.name = 'csrfmiddlewaretoken';
    token.value = csrfToken();
    var deliveryInput = document.createElement('input');
    deliveryInput.type = 'hidden';
    deliveryInput.name = 'delivery_id';
    deliveryInput.value = patch.delivery_id;
    form.appendChild(token);
    form.appendChild(deliveryInput);
    options.forEach(function (option) {
      var button = document.createElement('button');
      button.type = 'submit';
      button.name = 'status';
      button.value = option.value;
      button.className = 'btn-primary px-4 py-2 text-sm';
      button.textContent = option.label || option.value;
      form.appendChild(button);
    });
    host.appendChild(form);
  }

  function createDeliveryCard(patch) {
    var list = document.getElementById('courier-orders-list');
    if (!list) return null;
    Array.prototype.slice.call(list.children).forEach(function (child) {
      if (!child.getAttribute('data-delivery-id') &&
          child.textContent.indexOf('واگذارشدهای ندارید') !== -1) {
        list.removeChild(child);
      }
    });
    var article = document.createElement('article');
    article.setAttribute('data-delivery-id', patch.delivery_id);
    article.className = 'rounded-2xl border border-stone-200 bg-white p-5 shadow-sm';
    var head = document.createElement('div');
    head.className = 'flex flex-wrap items-start justify-between gap-3';
    var title = document.createElement('p');
    title.className = 'text-lg font-black text-coffee-900';
    title.textContent = 'سفارش #' + (patch.order_no || '');
    head.appendChild(title);
    var status = document.createElement('span');
    status.setAttribute('data-delivery-status', '');
    status.className = 'rounded-full bg-amber-50 px-3 py-1 text-xs font-black text-amber-800';
    head.appendChild(status);
    article.appendChild(head);
    var actions = document.createElement('div');
    actions.setAttribute('data-delivery-actions', '');
    article.appendChild(actions);
    list.insertBefore(article, list.firstChild);
    return article;
  }

  function removeDeliveryCards(deliveryId) {
    Array.prototype.forEach.call(
      document.querySelectorAll('[data-delivery-id]'),
      function (card) {
        if (String(card.getAttribute('data-delivery-id')) === String(deliveryId)) {
          card.parentNode.removeChild(card);
        }
      }
    );
  }

  function applyDeliveryPatch(patch, opts) {
    if (!patch || !patch.delivery_id) return false;
    if (patch.courier_visible === false) {
      removeDeliveryCards(patch.delivery_id);
      return true;
    }
    var create = !!(opts && opts.create);
    var seen = false;
    Array.prototype.forEach.call(
      document.querySelectorAll('[data-delivery-id]'),
      function (card) {
        if (String(card.getAttribute('data-delivery-id')) !== String(patch.delivery_id)) return;
        seen = true;
        var status = card.querySelector('[data-delivery-status]');
        if (status) {
          status.textContent = patch.status_label || patch.status || '';
          setTone(status, toneFor(patch.status));
        }
        if (patch.options !== undefined) {
          replaceActions(card.querySelector('[data-delivery-actions]'), patch);
        }
      }
    );
    if (!seen && create) createDeliveryCard(patch);
    return seen;
  }

  function handleEvent(data) {
    if (!data || typeof data.type !== 'string') return;
    if (data.type === 'live.connected' || data.type === 'pong') return;
    if (data.type === 'live.snapshot') {
      var keep = {};
      (data.deliveries || []).forEach(function (patch) {
        if (patch && patch.delivery_id) keep[String(patch.delivery_id)] = true;
      });
      // A reconnect is also a reconciliation pass: drop cards for deliveries
      // that were reassigned or are no longer visible to this courier.
      Array.prototype.forEach.call(
        document.querySelectorAll('[data-delivery-id]'),
        function (card) {
          if (!keep[String(card.getAttribute('data-delivery-id'))]) {
            card.parentNode.removeChild(card);
          }
        }
      );
      (data.deliveries || []).forEach(function (patch) {
        applyDeliveryPatch(patch, { create: true });
      });
      return;
    }
    if (data.type === 'delivery.assigned') {
      chime();
      toast('سفارش جدید ' + (data.order_no || '') + ' به شما واگذار شد.');
    } else if (data.type === 'delivery.status_changed') {
      toast('وضعیت سفارش ' + (data.order_no || '') + ' به «' +
        (data.status_label || data.status || '') + '» تغییر کرد.');
    } else {
      return;
    }
    applyDeliveryPatch(data, { create: true });
  }

  function connect() {
    var scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    var url = scheme + '//' + window.location.host +
      '/ws/courier/' + encodeURIComponent(cfg.storeSlug) + '/';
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
      // Catch-up comes from the server's live.snapshot frame on this socket.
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

  window.KafeyarCourierLiveDebug = {
    event: handleEvent,
    applyDelivery: applyDeliveryPatch
  };
})();
