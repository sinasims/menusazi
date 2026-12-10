/* KafeYar — cinematic menu experience.
   GSAP-driven entrance, scroll reveal, product-detail modal and sheet motion.
   Loaded AFTER gsap.min.js, ScrollTrigger.min.js and menu-cart.js.
   It never re-implements cart logic: the modal simply forwards actions to the
   original card, so pricing / idempotency in menu-cart.js stay untouched. */
(function () {
  'use strict';

  var reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var hasGsap = !!window.gsap;
  if (hasGsap && window.ScrollTrigger) { gsap.registerPlugin(ScrollTrigger); }
  if (!window.KafeyarMotion) { window.KafeyarMotion = {}; }

  /* Small feedback pulse when variant / modifier pricing updates a label. */
  window.KafeyarMotion.pricePop = function (el) {
    if (!el || !hasGsap || reduce) { return; }
    gsap.killTweensOf(el);
    gsap.fromTo(el, { scale: 1.15 }, { scale: 1, duration: 0.42, ease: 'back.out(3)', clearProps: 'transform' });
  };

  function $(id) { return document.getElementById(id); }
  function svgIcon(name, cls) {
    var NS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('class', 'mlx-icon ' + (cls || ''));
    svg.setAttribute('aria-hidden', 'true');
    var use = document.createElementNS(NS, 'use');
    use.setAttribute('href', '#i-' + name);
    use.setAttributeNS('http://www.w3.org/1999/xlink', 'xlink:href', '#i-' + name);
    svg.appendChild(use);
    return svg;
  }

  /* ------------------------------------------------------------------ */
  /* Keep emoji written by the legacy inline scripts, but show SVG icons */
  /* ------------------------------------------------------------------ */
  function paintFav(btn) {
    if (!btn || btn.dataset.mlxPainted) { return; }
    var on = (btn.textContent || '').indexOf('❤') !== -1;
    btn.dataset.mlxPainted = '1';
    btn.textContent = '';
    btn.appendChild(svgIcon('heart'));
    btn.classList.toggle('is-on', on);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  }
  function paintAdd(btn) {
    if (!btn || btn.dataset.mlxPainted) { return; }
    var done = (btn.textContent || '').indexOf('✓') !== -1;
    btn.dataset.mlxPainted = '1';
    btn.textContent = '';
    btn.appendChild(svgIcon(done ? 'check' : 'plus', 'mlx-icon--sm'));
    btn.appendChild(document.createTextNode(done ? ' اضافه شد' : ' افزودن به سبد'));
  }
  document.querySelectorAll('.fav-btn').forEach(paintFav);
  document.querySelectorAll('.add-to-cart').forEach(paintAdd);

  if ('MutationObserver' in window) {
    var iconObserver = new MutationObserver(function (records) {
      records.forEach(function (r) {
        var el = r.target;
        if (!el || !el.dataset) { return; }
        if (el.classList.contains('fav-btn')) { paintFav(el); }
        else if (el.classList.contains('add-to-cart')) { paintAdd(el); }
      });
    });
    document.querySelectorAll('.fav-btn, .add-to-cart').forEach(function (el) {
      iconObserver.observe(el, { childList: true, characterData: true, subtree: true });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Entrance choreography + scroll reveal                               */
  /* ------------------------------------------------------------------ */
  if (hasGsap && !reduce) {
    var intro = gsap.timeline({ defaults: { ease: 'expo.out' } });
    intro.from('.mlx-topline', { opacity: 0, y: -12, duration: 0.5 })
      .from('.mlx-logo', { opacity: 0, y: 20, scale: 0.9, duration: 0.75 }, '-=0.22')
      .from('.mlx-hero h1', { opacity: 0, y: 24, duration: 0.8 }, '-=0.48')
      .from('.mlx-hero-sub', { opacity: 0, y: 14, duration: 0.6 }, '-=0.5')
      .from('.mlx-hero-actions > *', { opacity: 0, y: 12, stagger: 0.08, duration: 0.5 }, '-=0.4')
      .from('.mlx-searchbar', { opacity: 0, y: -10, duration: 0.5, ease: 'power2.out' }, '-=0.35')
      .from('.mlx-chip', { opacity: 0, y: 10, stagger: 0.035, duration: 0.45, ease: 'power2.out' }, '-=0.3');

    if (window.ScrollTrigger && !window.Kafeyar3DMenu) {
      ScrollTrigger.batch('.mlx-card', {
        start: 'top 93%',
        onEnter: function (batch) {
          gsap.from(batch, {
            opacity: 0, y: 26, duration: 0.55, stagger: 0.07,
            ease: 'power3.out', overwrite: true, clearProps: 'transform,opacity'
          });
        }
      });
    }

    document.querySelectorAll('.mlx-card').forEach(function (card) {
      var spot = card.querySelector('.mlx-spotlight');
      if (!spot) { return; }
      card.addEventListener('mouseenter', function () { gsap.to(spot, { opacity: 1.35, duration: 0.4, ease: 'power2.out' }); });
      card.addEventListener('mouseleave', function () { gsap.to(spot, { opacity: 1, duration: 0.4, ease: 'power2.out' }); });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Product detail modal                                                */
  /* ------------------------------------------------------------------ */
  var openDialog = null;
  var dialogPrevFocus = null;
  var modal = $('product-modal');
  var currentCard = null;
  var lastFocused = null;
  var modelViewerLoading = false;
  var panelReadyTimer = null; // native fallback if GSAP ticker is asleep (background tab)
  var closeSafetyTimer = null;

  /* FLIP geometry: animate the detail panel out of the clicked product card.
     Only used in the light 3D mode; falls back to the original tween. */
  function flipGeometry(card, panel) {
    if (!window.Kafeyar3DMenu || !card || !panel) { return null; }
    var from = card.getBoundingClientRect();
    var to = panel.getBoundingClientRect();
    if (!from.width || !from.height || !to.width || !to.height) { return null; }
    function clamp(v, min, max) { return Math.max(min, Math.min(max, v)); }
    return {
      panel: panel,
      x: (from.left + from.width / 2) - (to.left + to.width / 2),
      y: (from.top + from.height / 2) - (to.top + to.height / 2),
      sx: clamp(from.width / to.width, 0.18, 1.35),
      sy: clamp(from.height / to.height, 0.18, 1.35)
    };
  }

  function fillSlot(id, nodes) {
    var slot = $(id);
    if (!slot) { return; }
    slot.textContent = '';
    (nodes || []).forEach(function (n) { slot.appendChild(n.cloneNode(true)); });
  }

  function ensureModelViewer(done, fail) {
    if (customElements.get('model-viewer')) { done(); return; }
    if (modelViewerLoading) { return; }
    modelViewerLoading = true;
    var s = document.createElement('script');
    s.src = (window.KAFEYAR_ORDER_CONFIG || {}).modelViewerUrl || '/static/vendor/model-viewer.min.js';
    s.onload = function () { modelViewerLoading = false; done(); };
    s.onerror = function () { modelViewerLoading = false; if (fail) fail(); };
    document.head.appendChild(s);
  }

  function setModelStatus(media, text, isError) {
    var el = media.querySelector('.mlx-model-loading');
    if (!el) {
      el = document.createElement('div');
      el.className = 'mlx-model-loading';
      el.setAttribute('role', 'status');
      el.setAttribute('aria-live', 'polite');
      var spinner = document.createElement('span');
      spinner.className = 'mlx-model-spinner';
      var label = document.createElement('span');
      label.className = 'mlx-model-loading-text';
      el.appendChild(spinner);
      el.appendChild(label);
      media.appendChild(el);
    }
    var textEl = el.querySelector('.mlx-model-loading-text');
    if (textEl) { textEl.textContent = text || ''; }
    if (isError) {
      el.classList.add('is-error');
      var spin = el.querySelector('.mlx-model-spinner');
      if (spin && spin.parentNode) { spin.parentNode.removeChild(spin); }
    }
    return el;
  }

  function clearModelStatus(media) {
    var el = media.querySelector('.mlx-model-loading');
    if (el && el.parentNode) { el.parentNode.removeChild(el); }
  }

  function syncModalOptions() {
    if (!modal || !currentCard) { return; }
    modal.querySelectorAll('.variant-option').forEach(function (v) {
      var original = currentCard.querySelector('.variant-option[data-variant-id="' + v.dataset.variantId + '"]');
      if (original) { v.dataset.selected = original.dataset.selected || '0'; }
    });
    modal.querySelectorAll('.mod-option').forEach(function (input) {
      var original = currentCard.querySelector('.mod-option[data-option-id="' + input.dataset.optionId + '"]');
      if (original) { input.checked = original.checked; }
    });
  }

  function syncModalPrice(animate) {
    if (!modal || !currentCard || !window.KafeyarPricing) { return; }
    var b = modal.querySelector('#pm-price b');
    if (!b) { return; }
    b.textContent = window.KafeyarPricing.fmt(window.KafeyarPricing.unitPrice(currentCard));
    if (animate && window.KafeyarMotion.pricePop) { window.KafeyarMotion.pricePop(b); }
  }

  function syncModalCartState() {
    if (!modal || !currentCard) { return; }
    var add = $('pm-add');
    var stepper = $('pm-stepper');
    var key = (window.KafeyarCart && window.KafeyarCart.currentKey) ? window.KafeyarCart.currentKey(currentCard) : '';
    var qty = 0;
    if (key && window.KafeyarCart && window.KafeyarCart.get) {
      (window.KafeyarCart.get() || []).forEach(function (x) {
        if (x.key === key) qty += Number(x.qty || 0);
      });
    }
    if (stepper) {
      stepper.dataset.cartKey = key;
      stepper.classList.toggle('hidden', qty === 0);
      var count = stepper.querySelector('[data-step-count]');
      if (count) count.textContent = String(qty).replace(/\d/g, function (d) { return '۰۱۲۳۴۵۶۷۸۹'[Number(d)]; });
      var incBtn = stepper.querySelector('[data-step="1"]');
      if (incBtn) {
        var pid = Number(stepper.dataset.qtyStepper || (currentCard && currentCard.dataset.id) || 0);
        var left = (window.KafeyarCart && window.KafeyarCart.stockLeft)
          ? window.KafeyarCart.stockLeft(pid) : null;
        incBtn.disabled = left !== null && left <= 0;
      }
    }
    if (add) add.classList.toggle('hidden', qty > 0);
  }

  function openModal(card) {
    if (!modal || !card) { return; }
    currentCard = card;
    lastFocused = document.activeElement;
    openDialog = 'product-modal';
    dialogPrevFocus = lastFocused;

    var media = $('pm-media');
    if (media) {
      media.textContent = '';
      var spot = document.createElement('span');
      spot.className = 'mlx-spotlight';
      media.appendChild(spot);
      var img = card.querySelector('.mlx-media img');
      var placeholder = card.querySelector('.mlx-placeholder');
      if (img) {
        var big = img.cloneNode(true);
        big.removeAttribute('loading');
        media.appendChild(big);
      } else if (placeholder) {
        media.appendChild(placeholder.cloneNode(true));
      }

      var modelUrl = card.dataset.modelUrl || '';
      if (modelUrl) {
        setModelStatus(media, 'مدل سهبعدی در حال لود شدن…');
        var modelFailed = function () {
          if (currentCard !== card || !media.isConnected) { return; }
          setModelStatus(media, 'خطا در لود مدل سهبعدی', true);
        };
        ensureModelViewer(function () {
          if (currentCard !== card || !media.isConnected) { return; }
          var viewer = document.createElement('model-viewer');
          viewer.setAttribute('src', modelUrl);
          viewer.setAttribute('alt', (card.dataset.name || '') + ' — مدل سهبعدی');
          viewer.setAttribute('camera-controls', '');
          viewer.setAttribute('auto-rotate', '');
          viewer.setAttribute('ar', '');
          viewer.setAttribute('shadow-intensity', '1');
          viewer.setAttribute('exposure', '1.1');
          if (img) { viewer.setAttribute('poster', img.getAttribute('src')); }
          viewer.addEventListener('load', function () {
            if (currentCard === card && media.isConnected) { clearModelStatus(media); }
          });
          viewer.addEventListener('error', modelFailed);
          media.textContent = '';
          media.appendChild(viewer);
          setModelStatus(media, 'مدل سهبعدی در حال لود شدن…');
        }, modelFailed);
      }
    }

    fillSlot('pm-tags', card.querySelectorAll('.mlx-tags > *'));
    var title = $('pm-title');
    if (title) { title.textContent = card.querySelector('h3') ? card.querySelector('h3').textContent.trim() : (card.dataset.name || ''); }
    fillSlot('pm-desc', card.querySelectorAll('.mlx-desc'));
    fillSlot('pm-meta', card.querySelectorAll('.mlx-meta'));
    if (window.KafeyarReviews && window.KafeyarReviews.fillProductModal) {
      window.KafeyarReviews.fillProductModal(card);
    }
    fillSlot('pm-price', card.querySelectorAll('.mlx-price'));
    fillSlot('pm-options', card.querySelectorAll('.mlx-variants, .mlx-mods'));
    syncModalOptions();
    syncModalPrice();
    window._kafeyarCurrentCard = currentCard;
    var add = $('pm-add');
    var modalStepper = $('pm-stepper');
    if (add) { add.disabled = !card.querySelector('.add-to-cart') || card.querySelector('.add-to-cart').disabled; }
    if (modalStepper) { modalStepper.dataset.qtyStepper = card.dataset.id || ''; }
    syncModalCartState();

    modal.hidden = false;
    document.body.style.overflow = 'hidden';

    if (hasGsap && !reduce) {
      var panel = modal.querySelector('.mlx-modal-panel');
      var flip = flipGeometry(card, panel);
      gsap.killTweensOf(['.mlx-modal-backdrop', '.mlx-modal-panel']);
      gsap.fromTo('.mlx-modal-backdrop', { opacity: 0 }, { opacity: 1, duration: 0.35, ease: 'power2.out' });
      if (flip) {
        gsap.fromTo(panel,
          {
            x: flip.x, y: flip.y, scaleX: flip.sx, scaleY: flip.sy,
            opacity: 0.3, rotationX: -8, transformPerspective: 1200
          },
          {
            x: 0, y: 0, scaleX: 1, scaleY: 1, opacity: 1, rotationX: 0,
            duration: 0.62, ease: 'expo.out', clearProps: 'transform,opacity'
          });
        gsap.fromTo('.mlx-modal-media > img, .mlx-modal-media model-viewer',
          { scale: 0.92, opacity: 0.25 },
          { scale: 1, opacity: 1, duration: 0.7, ease: 'expo.out', delay: 0.08, clearProps: 'transform,opacity' });
      } else {
        gsap.fromTo('.mlx-modal-panel',
          { opacity: 0, y: 34, scale: 0.965 },
          { opacity: 1, y: 0, scale: 1, duration: 0.55, ease: 'expo.out', clearProps: 'transform,opacity' });
      }
      gsap.from('.mlx-modal-info > *', { opacity: 0, y: 14, stagger: 0.055, duration: 0.45, ease: 'power3.out', delay: 0.12, clearProps: 'transform,opacity' });
      // If the browser suspends rAF (background tab), GSAP may never reach its
      // clearProps callback. Settle the panel with a native timer so it never
      // stays stuck at 30% opacity / FLIP geometry.
      if (panelReadyTimer) { clearTimeout(panelReadyTimer); }
      panelReadyTimer = setTimeout(function () {
        if (modal.hidden || !panel) { return; }
        gsap.set(panel, { clearProps: 'transform,opacity' });
        gsap.set('.mlx-modal-media > img, .mlx-modal-media model-viewer', { clearProps: 'transform,opacity' });
        panelReadyTimer = null;
      }, 900);
    }
    var closeBtn = modal.querySelector('.mlx-modal-close');
    if (closeBtn) { closeBtn.focus(); }
  }

  function closeModal() {
    if (!modal || modal.hidden) { return; }
    var done = false;
    var finish = function () {
      if (done) { return; }
      done = true;
      if (closeSafetyTimer) { clearTimeout(closeSafetyTimer); closeSafetyTimer = null; }
      if (panelReadyTimer) { clearTimeout(panelReadyTimer); panelReadyTimer = null; }
      modal.hidden = true;
      currentCard = null;
      document.body.style.overflow = '';
      if (hasGsap) { gsap.set('.mlx-modal-panel, .mlx-modal-media > img, .mlx-modal-media model-viewer', { clearProps: 'transform,opacity' }); }
      if (lastFocused && lastFocused.focus) { lastFocused.focus(); }
      openDialog = null;
      dialogPrevFocus = null;
    };
    if (hasGsap && !reduce) {
      var panel = modal.querySelector('.mlx-modal-panel');
      var flip = flipGeometry(currentCard, panel);
      var tl = gsap.timeline({ onComplete: finish });
      if (flip) {
        tl.to(panel, {
          x: flip.x, y: flip.y, scaleX: flip.sx, scaleY: flip.sy,
          opacity: 0, rotationX: -6, duration: 0.34, ease: 'power2.in'
        }, 0);
      } else {
        tl.to('.mlx-modal-panel', { opacity: 0, y: 18, scale: 0.975, duration: 0.24, ease: 'power2.in' }, 0);
      }
      tl.to('.mlx-modal-backdrop', { opacity: 0, duration: 0.22 }, 0);
      // Native safety net: never leave the dialog open if rAF is suspended.
      closeSafetyTimer = setTimeout(finish, 700);
    } else { finish(); }
  }

  document.addEventListener('click', function (e) {
    var card = e.target.closest ? e.target.closest('[data-product]') : null;
    if (modal && !modal.hidden) {
      if (e.target.closest('[data-modal-close]')) { closeModal(); return; }
      var mv = e.target.closest('#pm-options .variant-option');
      if (mv && currentCard) {
        var originalVariant = currentCard.querySelector('.variant-option[data-variant-id="' + mv.dataset.variantId + '"]');
        if (originalVariant) { originalVariant.click(); }
        syncModalOptions();
        syncModalPrice(true);
        return;
      }
      if (e.target.closest('#pm-add') && currentCard) {
        var originalAdd = currentCard.querySelector('.add-to-cart');
        if (originalAdd && !originalAdd.disabled) {
          originalAdd.click();
          syncModalCartState();
          if (hasGsap && !reduce) {
            gsap.fromTo($('pm-add'), { scale: 0.94 }, { scale: 1, duration: 0.4, ease: 'back.out(2.5)', clearProps: 'transform' });
          }
        }
        return;
      }
      var pmStep = e.target.closest('#pm-stepper [data-step]');
      if (pmStep && currentCard && window.KafeyarCart) {
        e.preventDefault();
        var key = (window.KafeyarCart.currentKey) ? window.KafeyarCart.currentKey(currentCard) : '';
        var delta = Number(pmStep.dataset.step);
        window.KafeyarCart.mutate(function (cart) {
          var idx = -1;
          cart.forEach(function (x, i) { if (x.key === key) idx = i; });
          if (idx < 0) return;
          if (delta > 0) {
            var left = window.KafeyarCart.stockLeft ? window.KafeyarCart.stockLeft(cart[idx].id) : null;
            if (left !== null && left <= 0) {
              // stock exhausted: never oversell — and always say so.
              if (window.KafeyarCart.toast && window.KafeyarCart.stockMessage) {
                window.KafeyarCart.toast(
                  window.KafeyarCart.stockMessage(cart[idx].id, cart[idx].name));
              }
              return;
            }
            cart[idx].qty = Math.min(50, Number(cart[idx].qty || 0) + 1);
          }
          else { cart[idx].qty = Number(cart[idx].qty || 0) - 1; if (cart[idx].qty < 1) cart.splice(idx, 1); }
        });
        syncModalCartState();
        return;
      }
    }
    if (!card) { return; }
    var detailBtn = e.target.closest ? e.target.closest('[data-detail]') : null;
    if (detailBtn) { e.preventDefault(); openModal(card); return; }
    if (e.target.closest('button, a, input, label, summary, details')) { return; }
    openModal(card);
  });

  modal && modal.addEventListener('change', function (e) {
    if (!e.target.classList.contains('mod-option') || !currentCard) { return; }
    var original = currentCard.querySelector('.mod-option[data-option-id="' + e.target.dataset.optionId + '"]');
    if (original) {
      original.checked = e.target.checked;
      original.dispatchEvent(new Event('change', { bubbles: true }));
    }
    syncModalOptions();
    syncModalPrice(true);
    syncModalCartState();
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      if (openDialog) {
        if (openDialog === 'product-modal') { closeModal(); return; }
        var name = openDialog;
        var el = document.getElementById(name + '-sheet');
        if (el && !el.classList.contains('hidden')) {
          if (window.KafeyarMotion && window.KafeyarMotion.cartClose) { window.KafeyarMotion.cartClose(name); }
        }
        openDialog = null;
        dialogPrevFocus = null;
        return;
      }
      if (modal && !modal.hidden) { closeModal(); }
    }
    if (e.key === 'Tab' && openDialog) {
      // Focus is trapped inside the open dialog (modal or bottom sheet).
      var scopeEl = (openDialog === 'product-modal') ? modal : document.getElementById(openDialog + '-sheet');
      if (!scopeEl) { return; }
      var focusables = Array.prototype.slice.call(
        scopeEl.querySelectorAll('button, [href], input, select, textarea, details, summary, model-viewer')
      ).filter(function (el) { return !el.disabled; });
      if (!focusables.length) { return; }
      var first = focusables[0], last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (document.activeElement === document.body) { first.focus(); }
    }
    if (e.key === 'Tab' && modal && !modal.hidden) {
      var focusables = modal.querySelectorAll('button, [href], input, select, textarea, model-viewer');
      if (!focusables.length) { return; }
      var first = focusables[0], last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });

  /* ------------------------------------------------------------------ */
  /* Cart / reservation sheet motion — called by menu-cart.js hooks       */
  /* ------------------------------------------------------------------ */
  var rowCounts = {};
  function sheetGeometry(name) {
    var wide = window.matchMedia('(min-width: 640px)').matches;
    var isCart = name === 'cart';
    if (wide) { return { xPercent: isCart ? -100 : 100, yPercent: 0 }; }
    return { xPercent: 0, yPercent: 100 };
  }

  window.KafeyarMotion.cartOpen = function (name) {
    var sheet = $(name + '-sheet');
    var overlay = $(name + '-overlay');
    openDialog = name;
    dialogPrevFocus = document.activeElement;
    if (!sheet || !hasGsap || reduce) { return; }
    var geo = sheetGeometry(name);
    gsap.killTweensOf([sheet, overlay]);
    gsap.fromTo(overlay, { opacity: 0 }, { opacity: 1, duration: 0.3, ease: 'power2.out' });
    gsap.fromTo(sheet,
      { xPercent: geo.xPercent, yPercent: geo.yPercent, opacity: 0.7 },
      { xPercent: 0, yPercent: 0, opacity: 1, duration: 0.6, ease: 'expo.out', clearProps: 'transform,opacity' });
  };

  window.KafeyarMotion.cartClose = function (name) {
    var sheet = $(name + '-sheet');
    var overlay = $(name + '-overlay');
    var finish = function () {
      if (sheet) { sheet.classList.add('hidden'); if (hasGsap) { gsap.set(sheet, { clearProps: 'transform,opacity' }); } }
      if (overlay) { overlay.classList.add('hidden'); if (hasGsap) { gsap.set(overlay, { clearProps: 'opacity' }); } }
      document.body.style.overflow = '';
      if (openDialog === name) { openDialog = null; dialogPrevFocus = null; }
    };
    if (!sheet || !hasGsap || reduce) { finish(); return true; }
    var geo = sheetGeometry(name);
    gsap.killTweensOf([sheet, overlay]);
    gsap.timeline({ onComplete: finish })
      .to(sheet, { xPercent: geo.xPercent, yPercent: geo.yPercent, opacity: 0, duration: 0.34, ease: 'power2.in' }, 0)
      .to(overlay, { opacity: 0, duration: 0.3 }, 0);
    return true;
  };

  window.KafeyarMotion.syncCart = function (count) {
    var sheet = $('cart-sheet');
    var lines = $('cart-lines');
    var bar = $('cart-bar');
    if (bar && hasGsap && !reduce && count > 0) {
      gsap.fromTo(bar, { scale: 0.97 }, { scale: 1, duration: 0.45, ease: 'back.out(2)', clearProps: 'transform' });
    }
    if (!sheet || !lines || sheet.classList.contains('hidden') || !hasGsap || reduce) { return; }
    var rows = lines.children;
    var previous = rowCounts.cart || 0;
    if (rows.length > previous) {
      var fresh = [];
      for (var i = previous; i < rows.length; i++) { fresh.push(rows[i]); }
      gsap.from(fresh, { opacity: 0, x: 18, duration: 0.35, stagger: 0.06, ease: 'power3.out', clearProps: 'transform,opacity' });
    }
    rowCounts.cart = rows.length;
  };

  /* ------------------------------------------------------------------ */
  /* Smooth "افزودنیها و جزئیات" disclosure (cards + modal)               */
  /* ------------------------------------------------------------------ */
  document.addEventListener('click', function (e) {
    var summary = e.target.closest ? e.target.closest('.mlx-mods > summary') : null;
    if (!summary) { return; }
    var details = summary.parentNode;
    var body = null;
    for (var i = 0; i < details.children.length; i++) {
      if (details.children[i].tagName === 'UL') { body = details.children[i]; break; }
    }
    if (!body || !hasGsap || reduce) { return; }  // native <details> behaviour
    e.preventDefault();
    if (details.dataset.animating === '1') { return; }
    details.dataset.animating = '1';
    gsap.killTweensOf(body);
    gsap.set(body, { overflow: 'hidden' });
    if (details.open) {
      gsap.to(body, {
        height: 0, opacity: 0, duration: 0.26, ease: 'power2.in',
        onComplete: function () {
          details.open = false;
          gsap.set(body, { clearProps: 'height,opacity,overflow' });
          delete details.dataset.animating;
        }
      });
    } else {
      details.open = true;
      gsap.fromTo(body,
        { height: 0, opacity: 0 },
        {
          height: body.scrollHeight, opacity: 1, duration: 0.34, ease: 'power2.out',
          onComplete: function () {
            gsap.set(body, { clearProps: 'height,opacity,overflow' });
            delete details.dataset.animating;
          }
        });
    }
  });
})();
