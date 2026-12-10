/* Mount Quill on the Django-admin BlogPost body textarea.
   Loaded via BlogPostAdmin.Media. Keeps the real #id_body in sync on submit.

   The editor chrome is styled by static/src/blog-admin-quill.css (declared in
   BlogPostAdmin.Media.css). It is NOT injected as a <style> element here:
   under CSP style-src a JS-created <style> has no request nonce and would be
   blocked, so the stylesheet has to arrive over the network. */
(function () {
  'use strict';
  function getCookie(name) {
    var m = document.cookie.match('(?:^|; )' + name.replace(/([$?*|{}\(\)\[\]\\\/\+^])/g, '\\$1') + '=([^;]*)');
    return m ? decodeURIComponent(m[1]) : '';
  }

  function uploadImage(file) {
    var body = new FormData();
    body.append('image', file);
    var csrf = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value || getCookie('csrftoken');
    return fetch('/manage/blog/upload-image/', {
      method: 'POST',
      headers: { 'X-CSRFToken': csrf },
      body: body,
      credentials: 'same-origin',
    }).then(function (r) { return r.json(); });
  }

  function insertImage(quill) {
    var input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/jpeg,image/png,image/webp';
    input.onchange = function () {
      var file = input.files && input.files[0];
      if (!file) return;
      uploadImage(file).then(function (res) {
        if (!res || !res.ok || !res.url) {
          alert((res && res.error) || '????? ????? ?????? ???.');
          return;
        }
        var range = quill.getSelection(true);
        var at = range ? range.index : quill.getLength();
        quill.insertEmbed(at, 'image', res.url, 'user');
        quill.setSelection(at + 1, 0, 'silent');
      }).catch(function () { alert('????? ????? ?????? ???.'); });
    };
    input.click();
  }

  function init() {
    var source = document.getElementById('id_body');
    if (!source || typeof Quill === 'undefined') return;
    if (source.dataset.quillMounted) return;
    source.dataset.quillMounted = '1';

    var host = document.createElement('div');
    host.id = 'blog-admin-editor';
    source.style.display = 'none';
    source.parentNode.insertBefore(host, source.nextSibling);

    var quill = new Quill(host, {
      theme: 'snow',
      placeholder: '??? ????? ?? ????? ???????...',
      modules: {
        toolbar: {
          container: [
            [{ header: [1, 2, 3, 4, false] }],
            ['bold', 'italic', 'underline', 'strike'],
            [{ color: [] }, { background: [] }],
            [{ list: 'ordered' }, { list: 'bullet' }],
            [{ align: [] }, { direction: 'rtl' }],
            ['blockquote', 'code-block', 'link', 'image'],
            ['clean'],
          ],
          handlers: {
            image: function () { insertImage(quill); }
          }
        },
      },
    });
    quill.clipboard.dangerouslyPasteHTML(source.value || '<p><br></p>');

    var toolbar = host.previousElementSibling;
    if (toolbar && toolbar.classList && toolbar.classList.contains('ql-toolbar')) {
      var wrap = document.createElement('div');
      wrap.id = 'blog-admin-quill-wrap';
      toolbar.parentNode.insertBefore(wrap, toolbar);
      wrap.appendChild(toolbar);
      wrap.appendChild(host);
    } else {
      host.id = 'blog-admin-quill-wrap';
    }

    var form = source.closest('form');
    if (form) {
      form.addEventListener('submit', function () {
        source.value = quill.root.innerHTML;
      });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
