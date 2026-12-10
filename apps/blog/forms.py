from django import forms
from django.utils.html import strip_tags

from apps.core.sanitize_html import sanitize_html
from apps.core.text import clean_plain_text

from .models import BlogPost


class BlogPostForm(forms.ModelForm):
    """Super-user editor: body HTML is reduced to the whitelist on save."""

    # Explicit DateTimeField (not SplitDateTimeField) so the single
    # datetime-local widget and its hidden initial widget stay consistent.
    published_at = forms.DateTimeField(
        label='تاریخ انتشار',
        required=False,
        widget=forms.DateTimeInput(
            attrs={'class': 'input', 'type': 'datetime-local'},
            format='%Y-%m-%dT%H:%M',
        ),
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M'],
    )

    class Meta:
        model = BlogPost
        fields = [
            'title', 'slug', 'summary', 'body', 'cover',
            'is_published', 'published_at',
        ]
        widgets = {
            'title': forms.TextInput(attrs={'class': 'input'}),
            'slug': forms.TextInput(attrs={'class': 'input text-left', 'dir': 'ltr'}),
            'summary': forms.Textarea(attrs={'class': 'input', 'rows': 2}),
            'body': forms.Textarea(attrs={
                'class': 'input', 'rows': 14, 'id': 'blog-body-source',
                'hidden': 'hidden',
            }),
            'is_published': forms.CheckboxInput(attrs={'class': 'rounded'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Slug is derived from the title in BlogPost.save() when left blank.
        self.fields['slug'].required = False
        # Accept the browser's datetime-local value on both create and invalid re-render.
        self.fields['published_at'].input_formats = [
            '%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M',
        ]

    def clean_body(self):
        return sanitize_html(self.cleaned_data.get('body') or '')

    def clean_title(self):
        return clean_plain_text(self.cleaned_data.get('title') or '', max_length=200, multiline=False)

    def clean_summary(self):
        summary = (self.cleaned_data.get('summary') or '').strip()
        # Plain text only - it is injected into <meta name="description">.
        return clean_plain_text(strip_tags(sanitize_html(summary)), max_length=400)