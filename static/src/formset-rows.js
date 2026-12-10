/* Dashboard: add as many inline formset rows as needed.
   Only touches the management form counter and clones a <template>; Django
   still validates and saves everything, so no server logic is duplicated. */
(function () {
  'use strict';

  function addRow(btn) {
    var section = btn.parentElement;
    var body = section ? section.querySelector('.space-y-3') : null;
    var tpl = document.getElementById(btn.dataset.formsetTemplate);
    var total = document.querySelector('input[name="' + btn.dataset.formsetPrefix + '-TOTAL_FORMS"]');
    if (!body || !tpl || !total) { return; }

    var index = parseInt(total.value, 10) || 0;
    var holder = document.createElement('div');
    holder.innerHTML = tpl.innerHTML.replace(/__INDEX__/g, String(index)).trim();
    var row = holder.firstElementChild;
    if (!row) { return; }

    var sort = row.querySelector('input[name$="-sort"]');
    if (sort) { sort.value = String(index); }
    body.appendChild(row);
    total.value = String(index + 1);

    var first = row.querySelector('input[type="text"]');
    if (first && first.focus) { first.focus(); }
    if (row.scrollIntoView) { row.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }
  }

  document.addEventListener('click', function (e) {
    var btn = e.target.closest ? e.target.closest('[data-formset-add]') : null;
    if (btn) { e.preventDefault(); addRow(btn); }
  });

  /* Mark a row for deletion. Django's can_delete=True handles the actual
     database delete on save; indices and TOTAL_FORMS stay untouched. */
  document.addEventListener('click', function (e) {
    var btn = e.target.closest ? e.target.closest('[data-row-delete]') : null;
    if (!btn) { return; }
    e.preventDefault();
    var row = btn.closest('.space-y-3 > div');
    if (!row) { return; }
    var del = row.querySelector('input[name$="-DELETE"]');
    if (del) { del.checked = true; }
    row.classList.add('hidden');
    row.setAttribute('aria-hidden', 'true');
  });
})();
