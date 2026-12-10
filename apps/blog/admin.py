from django.contrib import admin

from .forms import BlogPostForm
from .models import BlogPost


class BlogPostAdminForm(BlogPostForm):
    """Admin variant: keep Django's default textarea id/layout for #id_body."""

    class Meta(BlogPostForm.Meta):
        widgets = {
            **BlogPostForm.Meta.widgets,
            # Let admin render a normal textarea (Quill JS hides & enhances it).
            'body': admin.widgets.AdminTextareaWidget(attrs={'rows': 14}),
        }


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    form = BlogPostAdminForm
    list_display = ('title', 'is_published', 'published_at', 'updated_at')
    list_filter = ('is_published',)
    search_fields = ('title', 'summary')
    prepopulated_fields = {'slug': ('title',)}
    ordering = ('-published_at',)

    class Media:
        css = {'all': (
            'vendor/quill/quill.snow.css',
            # Real file, not a <style> injected from JS: CSP style-src only
            # accepts nonced inline blocks (see apps/core/middleware.py).
            'src/blog-admin-quill.css',
        )}
        js = ('vendor/quill/quill.js', 'src/blog-admin-quill.v2.js')
