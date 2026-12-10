/* Mount Quill on the Django-admin BlogPost body textarea.
   SUPERSEDED by blog-admin-quill.v2.js (the file BlogPostAdmin.Media loads);
   kept only as a reference for the older #blog-admin-editor markup.

   The editor chrome is styled by static/src/blog-admin-quill.css. It is NOT
   injected as a <style> element here: under CSP style-src a JS-created
   <style> has no request nonce and would be blocked. */
(function () {
  'use strict';
  function init() {
    var source = document.getElementById('id_body');
    if (!source || typeof Quill === 'undefined') return;
    // Avoid double-mount (admin can re-render widgets).
    if (source.dataset.quillMounted) return;
    source.dataset.quillMounted = '1';

    var host = document.createElement('div');
    host.id = 'blog-admin-editor';
    source.style.display = 'none';
    source.parentNode.insertBefore(host, source.nextSibling);

    var quill = new Quill(host, {
      theme: 'snow',
      placeholder: 'متن مقاله را بنویسید…',
      modules: {
        toolbar: [
          ['bold', 'italic', 'underline', 'strike'],
          ['blockquote', 'code-block'],
          [{ header: 1 }, { header: 2 }, { header: 3 }, { header: 4 }, false],
          [{ list: 'ordered' }, { list: 'bullet' }],
          [{ direction: 'rtl' }, { align: [] }],
          ['link', 'image'],
          ['clean'],
        ],
      },
    });
    quill.clipboard.dangerouslyPasteHTML(source.value || '<p><br></p>');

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
