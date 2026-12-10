"""Public blog: published posts only (drafts 404 for anonymous readers)."""
import secrets

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import user_passes_test
from django.templatetags.static import static

from apps.core.branding import brand_name, get_site_settings
from apps.core.seo import og_image_url, platform_organization

superuser_required = user_passes_test(lambda u: u.is_active and u.is_superuser)
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.text import get_valid_filename
from django.views.decorators.http import require_POST

from apps.core.ratelimit import RateLimitExceeded, consume, client_ip
from apps.core.validators import validate_store_image

from .models import BlogPost


def post_list(request):
    posts = BlogPost.objects.filter(is_published=True)
    
    # Build SEO context for blog list
    site = get_site_settings(request)
    brand = brand_name(site)
    site_url = request.build_absolute_uri()
    seo_context = {
        'type': 'website',
        'title': f'وبلاگ {brand}',
        'description': f'مقالات، نکات و اخبار از {brand}',
        'url': site_url,
        'image': og_image_url(request, site, fallback_static='vendor/brand/og-blog.png'),
        'image_alt': f'وبلاگ {brand}',
        'site_name': brand,
        'twitter_card': 'summary_large_image',
        **platform_organization(request, site),
    }

    return render(request, 'blog/list.html', {'posts': posts, 'seo_context': seo_context})


def post_detail(request, slug):
    post = get_object_or_404(
        BlogPost, slug=slug, is_published=True,
    )

    # Build SEO context for blog post (BlogPosting schema)
    site = get_site_settings(request)
    brand = brand_name(site)
    post_url = request.build_absolute_uri()
    seo_image = None
    if post.cover:
        seo_image = request.build_absolute_uri(post.cover.url)
    else:
        seo_image = og_image_url(request, site, fallback_static='vendor/brand/og-blog.png')

    blog_seo = {
        'type': 'article',
        'title': post.title,
        'description': post.summary or post.title,
        'url': post_url,
        'image': seo_image,
        'image_alt': post.title,
        'site_name': brand,
        'twitter_card': 'summary_large_image',
        'article': {
            'published_time': post.published_at,
            'modified_time': post.updated_at,
            'author': brand,
            'section': 'Blog',
            'tags': [],  # Could add tags if blog posts have tags
        },
        'breadcrumbs': [
            {'name': brand, 'url': request.build_absolute_uri('/')},
            {'name': 'وبلاگ', 'url': request.build_absolute_uri('/blog/')},
            {'name': post.title, 'url': post_url},
        ],
        **platform_organization(request, site),
    }

    return render(request, 'blog/detail.html', {'post': post, 'blog_seo': blog_seo})


@superuser_required
@require_POST
def upload_image(request):
    """Image upload endpoint for the blog Quill editor (super-user only).

    Reuses the same size/type validation as store about-images. The file is
    stored under ``blog/images/`` so the returned ``/media/...`` URL is
    accepted by ``apps.core.sanitize_html``.
    """
    try:
        consume('image_upload', f'user:{request.user.pk}')
    except RateLimitExceeded as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=429)

    image = request.FILES.get('image')
    if image is None:
        return JsonResponse({'ok': False, 'error': 'فایلی ارسال نشده است.'}, status=400)

    try:
        validate_store_image(image)
    except ValidationError as exc:
        return JsonResponse({'ok': False, 'error': ' '.join(exc.messages)}, status=400)

    name = get_valid_filename((image.name or 'image').replace('\\', '/').split('/')[-1])
    stem, _, ext = name.rpartition('.')
    ext = ext.lower() if ext else ''
    if ext not in {'jpg', 'jpeg', 'png', 'webp'}:
        ext = 'jpg'
        name = f'{stem or "image"}.jpg'
    image.name = f'{secrets.token_hex(6)}.{ext}'

    now = timezone.now()
    path = f'blog/images/{now:%Y}/{now:%m}/{image.name}'
    stored = default_storage.save(path, image)
    return JsonResponse({'ok': True, 'url': settings.MEDIA_URL + stored})
