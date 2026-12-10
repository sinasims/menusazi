"""Platform-level blog posts published on the SaaS landing site.

The super-user writes posts from ``/manage/blog/``; only published rows are
shown on ``/blog/`` and in the landing page's «از وبلاگ» section. Body markup
is HTML reduced by ``apps.core.sanitize_html`` (PRD safety: no script/style,
no event handlers, whitelisted tags only).
"""
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.core.files import AutoDeleteFilesMixin, RichTextCleanupMixin


class BlogPost(AutoDeleteFilesMixin, RichTextCleanupMixin, models.Model):
    title = models.CharField('عنوان', max_length=200)
    slug = models.SlugField(
        'اسلاک', max_length=220, unique=True, allow_unicode=True,
        help_text='برای آدرس صفحه؛ خالی بماند از عنوان ساخته می‌شود.',
    )
    summary = models.TextField(
        'خلاصه', max_length=400, blank=True,
        help_text='تک‌خطی برای کارت‌ها و متا دیسکریپشن.',
    )
    body = models.TextField('متن', blank=True)
    cover = models.ImageField(
        'کاور', upload_to='blog/covers/', blank=True, null=True,
    )
    is_published = models.BooleanField('منتشر شود', default=False)
    published_at = models.DateTimeField('تاریخ انتشار', default=timezone.now)
    created_at = models.DateTimeField('ایجاد', auto_now_add=True)
    updated_at = models.DateTimeField('ویرایش', auto_now=True)

    # Rich-text fields that may contain /media/... URLs (Quill editor uploads)
    _rich_text_fields = ['body', 'summary']

    class Meta:
        ordering = ['-published_at', '-id']

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        # Defence in depth: body must be whitelisted HTML (the form already does
        # this; the ORM path is covered here so a scripted import stays safe).
        from apps.core.sanitize_html import sanitize_html
        if self.body:
            self.body = sanitize_html(self.body)
        # Slug is optional in the form; derive it from the title once.
        if not self.slug:
            base = slugify(self.title, allow_unicode=True) or 'post'
            slug, n = base, 2
            while BlogPost.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f'{base}-{n}'
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('blog:detail', args=[self.slug])

    @property
    def excerpt(self):
        return self.summary or (self.body[:180] + '…' if self.body else '')
