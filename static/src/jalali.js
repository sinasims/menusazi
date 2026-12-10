/* Jalali calendar helpers + a small RTL date picker. No CDN dependencies. */
(function () {
  'use strict';

  var PERSIAN = '۰۱۲۳۴۵۶۷۸۹';
  var MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور',
    'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند'];
  var WEEKDAYS = ['ش', 'ی', 'د', 'س', 'چ', 'پ', 'ج'];

  function latinDigits(value) {
    return String(value == null ? '' : value)
      .replace(/[۰-۹]/g, function (c) { return String(PERSIAN.indexOf(c)); })
      .replace(/[٠-٩]/g, function (c) { return String(c.charCodeAt(0) - 1632); });
  }

  function faDigits(value) {
    return String(value == null ? '' : value).replace(/\d/g, function (c) {
      return PERSIAN[Number(c)];
    });
  }

  function pad(n) { return (n < 10 ? '0' : '') + n; }

  function div(a, b) { return Math.floor(a / b); }

  function g2d(gy, gm, gd) {
    var a = div(14 - gm, 12);
    var y = gy + 4800 - a;
    var m = gm + 12 * a - 3;
    return gd + div(153 * m + 2, 5) + 365 * y + div(y, 4) - div(y, 100) + div(y, 400) - 32045;
  }

  function d2g(jdn) {
    var j = jdn + 32044;
    var g = div(j, 146097);
    var dg = j % 146097;
    var c = div((div(dg, 36524) + 1) * 3, 4);
    var dc = dg - c * 36524;
    var b = div(dc, 1461);
    var db = dc % 1461;
    var a = div((div(db, 365) + 1) * 3, 4);
    var da = db - a * 365;
    var y = g * 400 + c * 100 + b * 4 + a;
    var m = div(da * 5 + 308, 153) - 2;
    var d = da - div((m + 4) * 153, 5) + 122;
    return { gy: y - 4800 + div(m + 2, 12), gm: (m + 2) % 12 + 1, gd: d + 1 };
  }

  function jalCal(jy) {
    var breaks = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
      1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178];
    var bl = breaks.length;
    var gy = jy + 621;
    var leapJ = -14;
    var jp = breaks[0];
    var jump = 0;
    var i;
    if (jy < jp || jy >= breaks[bl - 1]) return { gy: gy, march: 0, leap: 0 };
    for (i = 1; i < bl; i += 1) {
      var jm = breaks[i];
      jump = jm - jp;
      if (jy < jm) break;
      leapJ += div(jump, 33) * 8 + div(jump % 33, 4);
      jp = jm;
    }
    var n = jy - jp;
    leapJ += div(n, 33) * 8 + div((n % 33) + 3, 4);
    if (jump % 33 === 4 && jump - n === 4) leapJ += 1;
    var leapG = div(gy, 4) - div((div(gy, 100) + 1) * 3, 4) - 150;
    var march = 20 + leapJ - leapG;
    if (jump - n < 6) n = n - jump + div(jump + 4, 33) * 33;
    var leap = ((n + 1) % 33 - 1) % 4;
    if (leap === -1) leap = 4;
    return { gy: gy, march: march, leap: leap };
  }

  function toJalaali(gy, gm, gd) {
    var jdn = g2d(gy, gm, gd);
    var r = jalCal(gy - 621);
    var gy2 = gy - 621;
    var r0 = r;
    if (jdn < g2d(r.gy, 3, r.march)) { gy2 -= 1; r = jalCal(gy2); }
    var k = jdn - g2d(r.gy, 3, r.march);
    var jm, jd;
    if (k >= 0 && k <= 185) { jm = 1 + div(k, 31); jd = (k % 31) + 1; }
    else { k -= 186; jm = 7 + div(k, 30); jd = (k % 30) + 1; }
    return { jy: gy2, jm: jm, jd: jd };
  }

  function toGregorian(jy, jm, jd) {
    var r = jalCal(jy);
    var jdn = g2d(r.gy, 3, r.march) + (jm - 1) * 31 - div(jm, 7) * (jm - 7) + jd - 1;
    return d2g(jdn);
  }

  function jMonthLength(jy, jm) {
    if (jm <= 6) return 31;
    if (jm <= 11) return 30;
    return jalCal(jy).leap === 0 ? 30 : 29;
  }

  function parseJalali(value) {
    var raw = latinDigits(value).trim();
    var m = raw.match(/(\d{4})[\/\-](\d{1,2})[\/\-](\d{1,2})/);
    if (!m) return null;
    var jy = Number(m[1]), jm = Number(m[2]), jd = Number(m[3]);
    if (jy >= 1500) {
      try { return toJalaali(jy, jm, jd); } catch (e) { return null; }
    }
    if (jm < 1 || jm > 12 || jd < 1 || jd > jMonthLength(jy, jm)) return null;
    return { jy: jy, jm: jm, jd: jd };
  }

  function formatJalaliDate(j) {
    return faDigits(j.jy + '/' + pad(j.jm) + '/' + pad(j.jd));
  }

  function formatGregorianISO(j) {
    var g = toGregorian(j.jy, j.jm, j.jd);
    return g.gy + '-' + pad(g.gm) + '-' + pad(g.gd);
  }

  var picker = null, activeInput = null, viewJy = 1405, viewJm = 1;

  function ensurePicker() {
    if (picker) return picker;
    picker = document.createElement('div');
    picker.className = 'jalali-picker';
    picker.setAttribute('dir', 'rtl');
    picker.hidden = true;
    picker.innerHTML =
      '<div class="jalali-picker__head">' +
        '<button type="button" class="jalali-picker__nav" data-jnav="prev" aria-label="ماه قبل">‹</button>' +
        '<div class="jalali-picker__title" data-jtitle></div>' +
        '<button type="button" class="jalali-picker__nav" data-jnav="next" aria-label="ماه بعد">›</button>' +
      '</div>' +
      '<div class="jalali-picker__week">' + WEEKDAYS.map(function (d) {
        return '<span>' + d + '</span>';
      }).join('') + '</div>' +
      '<div class="jalali-picker__days" data-jdays></div>' +
      '<div class="jalali-picker__foot">' +
        '<button type="button" class="jalali-picker__today" data-jtoday>امروز</button>' +
        '<button type="button" class="jalali-picker__clear" data-jclear>پاک کردن</button>' +
      '</div>';
    document.body.appendChild(picker);

    picker.addEventListener('click', function (e) {
      var nav = e.target.closest('[data-jnav]');
      if (nav) {
        viewJm += nav.getAttribute('data-jnav') === 'next' ? 1 : -1;
        if (viewJm < 1) { viewJm = 12; viewJy -= 1; }
        if (viewJm > 12) { viewJm = 1; viewJy += 1; }
        render();
        return;
      }
      if (e.target.closest('[data-jtoday]')) {
        var now = new Date();
        var j = toJalaali(now.getFullYear(), now.getMonth() + 1, now.getDate());
        select(j);
        return;
      }
      if (e.target.closest('[data-jclear]')) {
        if (activeInput) { activeInput.value = ''; fire(activeInput); }
        close();
        return;
      }
      var day = e.target.closest('[data-jday]');
      if (day) {
        select({ jy: viewJy, jm: viewJm, jd: Number(day.getAttribute('data-jday')) });
      }
    });
    document.addEventListener('mousedown', function (e) {
      if (!picker || picker.hidden) return;
      if (picker.contains(e.target) || e.target === activeInput) return;
      close();
    });
    return picker;
  }

  function todayJ() {
    var now = new Date();
    return toJalaali(now.getFullYear(), now.getMonth() + 1, now.getDate());
  }

  function render() {
    ensurePicker();
    picker.querySelector('[data-jtitle]').textContent = faDigits(MONTHS[viewJm - 1] + ' ' + viewJy);
    var days = picker.querySelector('[data-jdays]');
    days.innerHTML = '';
    var first = toGregorian(viewJy, viewJm, 1);
    var firstDate = new Date(first.gy, first.gm - 1, first.gd);
    // JS: 0=Sun..6=Sat. Jalali week starts Saturday.
    var offset = (firstDate.getDay() + 1) % 7;
    var selected = activeInput ? parseJalali(activeInput.value) : null;
    var today = todayJ();
    for (var i = 0; i < offset; i += 1) {
      var empty = document.createElement('span');
      empty.className = 'jalali-picker__empty';
      days.appendChild(empty);
    }
    var len = jMonthLength(viewJy, viewJm);
    for (var d = 1; d <= len; d += 1) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'jalali-picker__day';
      btn.setAttribute('data-jday', String(d));
      btn.textContent = faDigits(d);
      if (selected && selected.jy === viewJy && selected.jm === viewJm && selected.jd === d) {
        btn.classList.add('is-selected');
      }
      if (today.jy === viewJy && today.jm === viewJm && today.jd === d) {
        btn.classList.add('is-today');
      }
      days.appendChild(btn);
    }
  }

  function position() {
    if (!activeInput || !picker) return;
    var r = activeInput.getBoundingClientRect();
    var top = window.scrollY + r.bottom + 6;
    var left = window.scrollX + r.left;
    picker.style.top = top + 'px';
    picker.style.left = Math.max(8, Math.min(left, window.scrollX + window.innerWidth - 310)) + 'px';
  }

  function open(input) {
    activeInput = input;
    var selected = parseJalali(input.value) || todayJ();
    viewJy = selected.jy;
    viewJm = selected.jm;
    render();
    picker.hidden = false;
    position();
  }

  function close() { if (picker) picker.hidden = true; activeInput = null; }

  function fire(input) {
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function select(j) {
    if (!activeInput) return;
    activeInput.value = formatJalaliDate(j);
    fire(activeInput);
    close();
  }

  function attach(input) {
    if (input.dataset.jalaliBound) return;
    input.dataset.jalaliBound = '1';
    input.addEventListener('focus', function () { open(input); });
    input.addEventListener('click', function () { open(input); });
    input.addEventListener('blur', function () {
      var v = latinDigits(input.value).trim();
      if (!v) return;
      var j = parseJalali(v);
      if (j) input.value = formatJalaliDate(j);
    });
  }

  function init(root) {
    (root || document).querySelectorAll('[data-jalali="date"]').forEach(attach);
  }

  window.KafeYarJalali = {
    latinDigits: latinDigits,
    faDigits: faDigits,
    parse: parseJalali,
    format: formatJalaliDate,
    toISO: formatGregorianISO,
    toJalaali: toJalaali,
    toGregorian: toGregorian,
    init: init
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { init(document); });
  } else {
    init(document);
  }
})();
