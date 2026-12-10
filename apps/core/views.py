"""Platform home, health probe and public policy pages."""
import json
import logging

from django.conf import settings
from django.db import connection
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from apps.core.branding import (
    apply_brand,
    brand_name,
    brand_name_latin,
    brand_tagline,
    default_meta_description,
    get_site_settings,
)
from apps.themes.services import get_or_create_store_theme
from apps.core.ratelimit import RateLimitExceeded, rate_limit
from apps.core.seo import og_image_url, platform_organization

logger = logging.getLogger('apps.core.csp')

DEFAULT_HERO = {
    'badge': '🚀 ساخته‌شده برای کافه‌ها و رستوران‌های ایران',
    'title_prefix': 'منوی دیجیتال کافه‌ات رو',
    'title_highlight': 'بساز',
    'title_suffix': '؛ فقط با یک اسکن!',
}
DEFAULT_FEATURES_TITLE = 'هر آنچه یک کافه مدرن لازم دارد'
DEFAULT_FEATURES_SUBTITLE = (
    'از زیردامنه اختصاصی تا میزهای QR؛ {brand} همه‌چیز را برای حضور دیجیتال '
    'کافه تو فراهم کرده است.'
)
DEFAULT_FAQ_TITLE = 'هر سوالی که دارید اینجاست'

DEFAULT_FEATURES = [
    {'icon': '🌐', 'title': 'زیردامنه اختصاصی',
     'text': 'آدرس مخصوص کافه خودت را بگیر؛ مثل rosta — متعلق به تو، برای همیشه.'},
    {'icon': '🧾', 'title': 'منوی زنده',
     'text': 'قیمت، تخفیف و موجودی را در چند ثانیه عوض کن؛ تغییر بلافاصله روی گوشی مشتری اعمال می‌شود.'},
    {'icon': '📱', 'title': 'کد QR خودکار',
     'text': 'برای هر میز یک QR اختصاصی؛ آماده دانلود و چاپ، با لینک مستقیم منوی همان میز.'},
    {'icon': '🎨', 'title': 'پوسته اختصاصی',
     'text': 'رنگ برند، فونت، لوگو و تصویر کاور را با حال‌وهوای کافه‌ات هماهنگ کن.'},
    {'icon': '🪑', 'title': 'مدیریت میزها',
     'text': 'وضعیت آزاد، اشغال و رزرو هر میز را از پنل کنترل کن؛ اسکن QR هرگز میز را آزاد نمی‌کند.'},
    {'icon': '🌙', 'title': 'حالت تیره خودکار',
     'text': 'برای فضای شب کافه، منو خودکار به حالت تاریک می‌رود؛ بدون تنظیم اضافه.'},
    {'icon': '🔒', 'title': 'امنیت چندمستأجری',
     'text': 'داده‌های هر فروشگاه کاملاً جداست؛ هیچ‌کس به اطلاعات فروشگاه دیگر دسترسی ندارد.'},
    {'icon': '⚡', 'title': 'موبایل‌محور و سبک',
     'text': 'منو روی گوشی مشتری سریع و خوانا باز می‌شود؛ بدون نیاز به نصب هیچ برنامه‌ای.'},
]

DEFAULT_FAQ = [
    {'q': 'مشتری برای دیدن منو باید اپلیکیشن نصب کند؟',
     'a': 'خیر. مشتری فقط کد QR روی میز را اسکن می‌کند و منو مستقیم در مرورگر موبایل باز می‌شود؛ حتی می‌تواند منو را مثل یک اپ روی صفحه گوشی ذخیره کند.'},
    {'q': 'زیردامنه اختصاصی یعنی چه؟',
     'a': 'کافه شما یک آدرس مخصوص می‌گیرد؛ مثلا rosta. دامنه شما. این آدرس فقط به شما تعلق دارد و هیچ فروشگاه دیگری به اطلاعات شما دسترسی ندارد. در پلن‌های پولی می‌توانید دامنه اختصاصی خودتان را هم متصل کنید.'},
    {'q': 'تغییر قیمت یا ناموجود کردن محصول چقدر طول می‌کشد؟',
     'a': 'کمتر از ده ثانیه. از پنل مدیریت محصول را ویرایش یا خاموش کنید؛ تغییر بلافاصله روی منوی مشتری اعمال می‌شود و دیگر نیازی به چاپ دوباره نیست.'},
    {'q': 'آیا می‌توانم ظاهر منو را با برند کافه‌ام هماهنگ کنم؟',
     'a': 'بله. رنگ اصلی، رنگ تاکیدی، فونت، لوگو، تصویر کاور، بخش‌های نمایشی و ترتیب آن‌ها کاملا قابل شخصی‌سازی است تا منو دقیقا حس کافه شما را منتقل کند.'},
    {'q': 'اسکن QR با میزهای اشغال‌شده چه می‌کند؟',
     'a': 'هیچ! اسکن QR فقط منوی همان میز را باز می‌کند و هرگز وضعیت میز را تغییر نمی‌دهد. آزاد کردن میز فقط از طریق کارکنان و با ثبت در تاریخچه انجام می‌شود.'},
    {'q': 'چطور هزینه اشتراک را پرداخت کنم؟',
     'a': 'از پنل مدیریت، مدت موردنظرتان را انتخاب و از طریق درگاه زرین‌پال پرداخت می‌کنید؛ اشتراک فوراً فعال می‌شود و هر زمان بخواهید از همان صفحه قابل تمدید است.'},
]


def _site_value(site, field, default=''):
    """Value from SiteSettings, else the provided default."""
    value = getattr(site, field, '') if site is not None else ''
    return value or default


def _sample_href(store):
    """Public href of a store's menu for the landing-page showcase.

    Reserved slugs (``cafe``, ``menu``…) are skipped by the subdomain branch
    of ``CurrentStoreMiddleware``, so ``store.menu_url`` would point back at
    this landing page. Fall back to the always-working path route instead.
    """
    from apps.tenants.slug import RESERVED_SLUGS

    if store.slug in RESERVED_SLUGS:
        return f'/m/{store.slug}/'
    return store.menu_url


def landing(request):
    """Marketing landing page (plans, showcase and copy are read from the DB)."""
    from apps.blog.models import BlogPost
    from apps.core.models import LandingFAQ, LandingFeature
    from apps.subscriptions.models import SubscriptionPlan
    from apps.tenants.models import Store

    site = get_site_settings(request)
    brand = brand_name(site)
    tagline = brand_tagline(site)

    plans = SubscriptionPlan.objects.filter(is_active=True).order_by('sort', 'price')
    # Legacy seeded copy may still carry the original product name.
    for plan in plans:
        plan.features = [apply_brand(feature, site) for feature in (plan.features or [])]
        plan.description = apply_brand(plan.description, site)
    featured = (
        Store.objects.filter(status=Store.Status.ACTIVE)
        .order_by('-is_featured', '-updated_at')[:8]
    )
    demo_store = featured.first()
    # Super-user picks the showcase menus with the «نمایش در صفحه اصلی»
    # toggle on the store detail page; they are rendered as a gallery.
    sample_menus = [
        {'store': s, 'href': _sample_href(s)}
        for s in Store.objects.filter(
            status=Store.Status.ACTIVE, is_featured=True,
        ).order_by('-updated_at')[:6]
    ]
    blog_posts = BlogPost.objects.filter(is_published=True)[:3]

    # Admin-editable feature cards; fall back to the built-in defaults when
    # the super-user has not created any rows yet.
    features = [
        {
            'icon': item.icon,
            'title': apply_brand(item.title, site),
            'text': apply_brand(item.text, site),
        }
        for item in LandingFeature.objects.filter(is_active=True)
    ] or DEFAULT_FEATURES

    faq = [
        {
            'q': apply_brand(item.question, site),
            'a': apply_brand(item.answer, site),
        }
        for item in LandingFAQ.objects.filter(is_active=True)
    ] or DEFAULT_FAQ

    landing_copy = {
        'badge': _site_value(site, 'hero_badge', DEFAULT_HERO['badge']),
        'title_prefix': _site_value(site, 'hero_title_prefix', DEFAULT_HERO['title_prefix']),
        'title_highlight': _site_value(site, 'hero_title_highlight', DEFAULT_HERO['title_highlight']),
        'title_suffix': _site_value(site, 'hero_title_suffix', DEFAULT_HERO['title_suffix']),
        'subtitle': _site_value(
            site, 'hero_subtitle',
            f'با {brand} در چند دقیقه منوی آنلاین کافه‌ات رو می‌سازی، زیردامنه اختصاصی می‌گیری '
            'و کد QR روی میزها می‌چسبانی. بدون اپلیکیشن، بدون هزینه چاپ مجدد، با تمام '
            'حال‌وهوای برند تو.',
        ),
        'features_title': _site_value(site, 'features_title', DEFAULT_FEATURES_TITLE),
        'features_subtitle': _site_value(
            site, 'features_subtitle',
            DEFAULT_FEATURES_SUBTITLE.format(brand=brand),
        ),
        'faq_title': _site_value(site, 'faq_title', DEFAULT_FAQ_TITLE),
    }

    # Build SEO context for landing page
    site_url = request.build_absolute_uri('/')
    seo_context = {
        'type': 'website',
        'title': f'{brand} — منوی دیجیتال و سامانه مدیریت کافه و رستوران',
        'description': default_meta_description(site) or tagline,
        'url': site_url,
        'image': og_image_url(request, site, fallback_static='vendor/brand/og-landing.png'),
        'image_alt': f'{brand} — پلتفرم منوی دیجیتال کافه و رستوران',
        'site_name': brand,
        'twitter_card': 'summary_large_image',
        **platform_organization(request, site),
        'json_ld_extra': [
            json.dumps({
                "@type": "SoftwareApplication",
                "@id": f"{site_url}#software",
                "name": brand,
                "applicationCategory": "BusinessApplication",
                "operatingSystem": "Cloud",
                "offers": {
                    "@type": "Offer",
                    "price": "0",
                    "priceCurrency": "IRR",
                    "availability": "https://schema.org/InStock"
                },
                "description": tagline,
                "featureList": [
                    "منوی دیجیتال با زیردامنه اختصاصی",
                    "کد QR برای هر میز",
                    "مدیریت سفارش، رزرو و مشتری",
                    "پوسته قابل شخصی‌سازی",
                    "حالت تیره خودکار",
                    "چندمستأجری امن"
                ]
            }, ensure_ascii=False)
        ]
    }

    return render(
        request,
        'landing.html',
        {
            'plans': plans,
            'featured_stores': featured,
            'features': features,
            'faq': faq,
            'landing_copy': landing_copy,
            'demo_store': demo_store,
            'demo_url': _sample_href(demo_store) if demo_store else '',
            'sample_menus': sample_menus,
            'blog_posts': blog_posts,
            'seo_context': seo_context,
        },
    )


def home(request):
    """Root view — dispatch by tenant context set by CurrentStoreMiddleware."""
    if getattr(request, 'tenant_missing', False):
        raise Http404('فروشگاهی با این آدرس پیدا نشد.')
    if getattr(request, 'tenant', None) is not None:
        from apps.publicmenu.views import menu_view

        return menu_view(request)
    return landing(request)


def health(request):
    """Lightweight dependency probe for uptime checks (no secrets exposed)."""
    checks = {}
    healthy = True

    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        checks['database'] = 'ok'
    except Exception:
        checks['database'] = 'error'
        healthy = False

    try:
        import redis

        client = redis.Redis.from_url(
            settings.CELERY_BROKER_URL, socket_connect_timeout=1, socket_timeout=1,
        )
        checks['redis'] = 'ok' if client.ping() else 'error'
    except Exception:
        checks['redis'] = 'error'
        healthy = False

    if getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
        checks['worker'] = 'eager'
    else:
        try:
            from config.celery import app as celery_app

            replies = celery_app.control.ping(timeout=1)
            checks['worker'] = 'ok' if replies else 'offline'
        except Exception:
            checks['worker'] = 'offline'

    return JsonResponse(
        {'status': 'ok' if healthy else 'degraded', 'checks': checks},
        status=200 if healthy else 503,
    )


def ai_txt(request):
    """Serve ai.txt — AI Training Data Preferences."""
    from django.templatetags.static import static
    from django.shortcuts import redirect
    return redirect(static('ai.txt'), permanent=True)


def llms_txt(request):
    """Serve llms.txt — LLM Training Data Preferences."""
    from django.templatetags.static import static
    from django.shortcuts import redirect
    return redirect(static('llms.txt'), permanent=True)


def robots(request):
    """robots.txt with rules for search engines and AI crawlers.

    AI-specific user-agents:
    - GPTBot (OpenAI)
    - ChatGPT-User (OpenAI browsing)
    - ClaudeBot / Claude-Web (Anthropic)
    - PerplexityBot (Perplexity)
    - Google-Extended (Google AI / Bard / Gemini)
    - BingBot / BingPreview (Microsoft)
    - CCBot (Common Crawl)
    - AppleBot (Apple)
    - Meta-ExternalAgent / Meta-ExternalFetcher (Meta)
    - Bytespider (ByteDance/TikTok)
    - YouBot (You.com)
    - OmniBot (Omni)
    """
    base_url = request.build_absolute_uri('/')
    sitemap_url = request.build_absolute_uri(reverse('core:sitemap'))

    lines = [
        '# robots.txt for منوسازی / MenuSazi',
        f'# Generated: {timezone.now().strftime("%Y-%m-%d %H:%M:%S")}',
        '',
        '# === General crawlers ===',
        'User-agent: *',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /courier/',
        'Disallow: /health/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Allow: /static/',
        'Allow: /media/',
        f'Sitemap: {sitemap_url}',
        '',
        '# === AI Crawlers (Training) ===',
        '# These bots crawl for LLM training data.',
        '# We disallow tenant content (/m/) by default — store owners control via their settings.',
        'User-agent: GPTBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: ChatGPT-User',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: ClaudeBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: Claude-Web',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: PerplexityBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: Google-Extended',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: BingBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: CCBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: AppleBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: Meta-ExternalAgent',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: Meta-ExternalFetcher',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: Bytespider',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: YouBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        'User-agent: OmniBot',
        'Disallow: /m/',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 10',
        '',
        '# === AI Crawlers (Browsing / Real-time) ===',
        '# These agents fetch pages on-demand for user queries (not training).',
        '# Allow them to access public content for better answers.',
        'User-agent: ChatGPT-User',
        'Allow: /',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 5',
        '',
        'User-agent: PerplexityBot',
        'Allow: /',
        'Disallow: /dashboard/',
        'Disallow: /manage/',
        'Disallow: /api/',
        'Disallow: /auth/',
        'Disallow: /billing/',
        'Disallow: /register/',
        'Disallow: /django-admin/',
        'Crawl-delay: 5',
        '',
        f'Sitemap: {sitemap_url}',
    ]
    return HttpResponse('\n'.join(lines) + '\n', content_type='text/plain; charset=utf-8')


def favicon(request):
    """Serve the favicon for legacy /favicon.ico requests."""
    from django.shortcuts import redirect

    return redirect(static('favicon/favicon.ico'), permanent=True)


def webmanifest(request):
    """Serve ``site.webmanifest`` with the live admin-configured brand.

    The name/short_name follow the ``SiteSettings`` singleton (falling back to
    ``.env``), so renaming the platform in the admin never needs a re-deploy.
    Includes PWA shortcuts for quick actions.
    """
    site = get_site_settings(request)
    full_name = brand_name(site)
    short_name = brand_name_latin(site) or full_name

    payload = {
        'name': full_name,
        'short_name': short_name,
        'description': default_meta_description(site),
        'lang': 'fa',
        'dir': 'rtl',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'orientation': 'portrait-primary',
        'background_color': '#ffffff',
        'theme_color': '#6d4031',
        'icons': [
            {
                'src': static('favicon/web-app-manifest-192x192.png'),
                'sizes': '192x192',
                'type': 'image/png',
                'purpose': 'any maskable',
            },
            {
                'src': static('favicon/web-app-manifest-512x512.png'),
                'sizes': '512x512',
                'type': 'image/png',
                'purpose': 'any maskable',
            },
        ],
        # PWA shortcuts for quick actions from home screen
        'shortcuts': [
            {
                'name': 'منوی من',
                'short_name': 'منو',
                'description': 'مشاهده منوی کافه خودم',
                'url': '/dashboard/menu/',
                'icons': [{ 'src': static('favicon/web-app-manifest-192x192.png'), 'sizes': '192x192' }],
            },
            {
                'name': 'سفارشات',
                'short_name': 'سفارشات',
                'description': 'مدیریت سفارش‌های دریافتی',
                'url': '/dashboard/orders/',
                'icons': [{ 'src': static('favicon/web-app-manifest-192x192.png'), 'sizes': '192x192' }],
            },
            {
                'name': 'تنظیمات ظاهر',
                'short_name': 'ظاهر',
                'description': 'شخصی‌سازی رنگ، فونت و لوگو',
                'url': '/dashboard/theme/',
                'icons': [{ 'src': static('favicon/web-app-manifest-192x192.png'), 'sizes': '192x192' }],
            },
        ],
        # Screenshots for app store listings (optional but recommended)
        'screenshots': [
            {
                'src': static('favicon/web-app-manifest-512x512.png'),
                'sizes': '512x512',
                'type': 'image/png',
                'form_factor': 'wide',
                'label': 'منوی دیجیتال کافه',
            },
            {
                'src': static('favicon/web-app-manifest-512x512.png'),
                'sizes': '512x512',
                'type': 'image/png',
                'form_factor': 'narrow',
                'label': 'منوی موبایل',
            },
        ],
        'categories': ['food', 'business', 'productivity'],
        'prefer_related_applications': False,
        # AI/Assistant fields
        'iarc_rating_id': 'e84b072d-71b3-4d3e-86ae-31a8ce4e53b7',  # Generic "Everyone" rating
        'protocol_handlers': [
            {
                'protocol': 'web+menusazi',
                'url': '/dashboard/menu/?item=%s',
                'title': 'Open in MenuSazi'
            }
        ],
        'share_target': {
            'action': '/dashboard/menu/share/',
            'method': 'POST',
            'enctype': 'multipart/form-data',
            'params': {
                'title': 'title',
                'text': 'text',
                'url': 'url',
                'files': [{'name': 'media', 'accept': ['image/*', 'application/pdf']}]
            }
        },
        'edge_side_panel': {
            'preferred_width': 400
        },
    }
    response = JsonResponse(payload)
    # Brand can change at any moment; never let a stale copy be cached.
    response['Cache-Control'] = 'no-cache'
    return response


def store_webmanifest(request, slug=None):
    """Serve a store-specific ``site.webmanifest`` for PWA installation on the public menu.

    The manifest is scoped to the store's public menu URL so that "Add to Home Screen"
    on mobile creates an app-like experience that opens directly to this store's menu,
    hiding the browser address bar completely (display: standalone).

    Works with:
    - Subdomain: cafe.menusazi.ir  -> scope/start_url = '/'
    - Path-based: menusazi.ir/m/cafe/  -> scope/start_url = '/m/cafe/'
    - Custom domain: mycasafe.ir  -> scope/start_url = '/'

    The store is resolved from ``request.tenant`` (set by TenantMiddleware).
    The ``slug`` parameter is captured by the URL pattern but not used directly.
    """
    store = getattr(request, 'tenant', None)
    if store is None:
        raise Http404

    theme = get_or_create_store_theme(store)

    # Determine the base URL for this store's menu.
    # If accessed via subdomain/custom domain, the menu is at root.
    # If accessed via path (menusazi.ir/m/slug/), the menu is at /m/slug/.
    # We can detect this from the request path.
    path = request.path
    if path.startswith('/m/'):
        # Path-based access: /m/slug/
        base = '/m/' + store.slug + '/'
    else:
        # Subdomain or custom domain: menu is at root
        base = '/'

    # Use store's custom favicon if available, else fall back to menu defaults
    favicon_urls = theme.get_favicon_urls(request)

    # Store name for the app
    full_name = store.name
    short_name = store.name[:12]  # Max ~12 chars for home screen

    # Theme color from store theme
    theme_color = theme.primary_color or '#6d4031'
    background_color = '#ffffff'

    # Shortcuts for quick actions
    shortcuts = [
        {
            'name': 'سفارش آنلاین',
            'short_name': 'سفارش',
            'description': 'سفارش آنلاین از منوی ' + store.name,
            'url': base,
            'icons': [{ 'src': favicon_urls['png'], 'sizes': '192x192' }],
        },
    ]
    # Add reservation shortcut if enabled
    # working_hours is a JSONField (dict), check if it has data
    if theme.show_hours and store.working_hours:
        shortcuts.append({
            'name': 'رزرو میز',
            'short_name': 'رزرو',
            'description': 'رزرو میز در ' + store.name,
            'url': base + '#reserve',
            'icons': [{ 'src': favicon_urls['png'], 'sizes': '192x192' }],
        })

    payload = {
        'name': full_name,
        'short_name': short_name,
        'description': store.description or ('منوی دیجیتال ' + store.name),
        'lang': 'fa',
        'dir': 'rtl',
        'start_url': base,
        'scope': base,
        'display': 'standalone',
        'orientation': 'portrait-primary',
        'background_color': background_color,
        'theme_color': theme_color,
        'icons': [
            {
                'src': favicon_urls['png'],
                'sizes': '192x192',
                'type': 'image/png',
                'purpose': 'any maskable',
            },
            {
                'src': favicon_urls['svg'],
                'sizes': '512x512',
                'type': 'image/svg+xml',
                'purpose': 'any maskable',
            },
        ],
        'shortcuts': shortcuts,
        'categories': ['food', 'business'],
        'prefer_related_applications': False,
        # AI/Assistant fields
        'iarc_rating_id': 'e84b072d-71b3-4d3e-86ae-31a8ce4e53b7',
        'protocol_handlers': [
            {
                'protocol': 'web+menusazi',
                'url': base + '?item=%s',
                'title': 'Open in ' + store.name
            }
        ],
        'share_target': {
            'action': base + 'share/',
            'method': 'POST',
            'enctype': 'multipart/form-data',
            'params': {
                'title': 'title',
                'text': 'text',
                'url': 'url',
                'files': [{'name': 'media', 'accept': ['image/*']}]
            }
        },
        'edge_side_panel': {
            'preferred_width': 360
        },
    }
    response = JsonResponse(payload)
    # Store branding can change; don't cache aggressively.
    response['Cache-Control'] = 'no-cache'
    return response


def sitemap(request):
    from xml.sax.saxutils import escape

    from apps.blog.models import BlogPost
    from apps.tenants.models import Store

    entries = [
        {'loc': request.build_absolute_uri('/'), 'changefreq': 'daily', 'priority': '1.0'},
        {'loc': request.build_absolute_uri('/register/'), 'changefreq': 'monthly', 'priority': '0.7'},
        {'loc': request.build_absolute_uri('/auth/login/'), 'changefreq': 'monthly', 'priority': '0.4'},
        {'loc': request.build_absolute_uri('/blog/'), 'changefreq': 'daily', 'priority': '0.8'},
        {'loc': request.build_absolute_uri('/privacy/'), 'changefreq': 'yearly', 'priority': '0.2'},
        {'loc': request.build_absolute_uri('/terms/'), 'changefreq': 'yearly', 'priority': '0.2'},
    ]

    for slug, updated_at in Store.objects.filter(
        status=Store.Status.ACTIVE,
    ).values_list('slug', 'updated_at'):
        entries.append({
            'loc': request.build_absolute_uri(f'/m/{slug}/'),
            'lastmod': updated_at.date().isoformat() if updated_at else '',
            'changefreq': 'daily',
            'priority': '0.8',
        })

    for post in BlogPost.objects.filter(is_published=True).only('slug', 'updated_at', 'published_at'):
        last = post.updated_at or post.published_at
        entries.append({
            'loc': request.build_absolute_uri(post.get_absolute_url()),
            'lastmod': last.date().isoformat() if last else '',
            'changefreq': 'weekly',
            'priority': '0.6',
        })

    body = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for item in entries:
        body.append('  <url>')
        body.append(f'    <loc>{escape(item["loc"])}</loc>')
        if item.get('lastmod'):
            body.append(f'    <lastmod>{escape(str(item["lastmod"]))}</lastmod>')
        if item.get('changefreq'):
            body.append(f'    <changefreq>{escape(item["changefreq"])}</changefreq>')
        if item.get('priority'):
            body.append(f'    <priority>{escape(item["priority"])}</priority>')
        body.append('  </url>')
    body.append('</urlset>')
    return HttpResponse('\n'.join(body), content_type='application/xml; charset=utf-8')


def privacy(request):
    return render(request, 'legal/privacy.html')


def terms(request):
    return render(request, 'legal/terms.html')


# --------------------------------------------------------------------- #
# CSP violation reports
# --------------------------------------------------------------------- #
@csrf_exempt
def csp_report(request):
    """Collect Content-Security-Policy violations while in report-only mode.

    Browsers POST ``{"csp-report": {...}}`` here when the policy is violated.
    Nothing is stored — the payload is only logged, so a mis-configured policy
    is visible in the application log without growing an unbounded table.
    Always answers 204: a failing collector must never affect the page.
    """
    if request.method != 'POST':
        return HttpResponse(status=405)

    try:
        rate_limit(request, 'csp_report')
    except RateLimitExceeded:
        return HttpResponse(status=429)

    try:
        payload = json.loads(request.body.decode('utf-8', 'replace') or '{}')
    except (ValueError, UnicodeDecodeError):
        payload = {}

    report = payload.get('csp-report') or payload.get('csp_report') or payload
    if not isinstance(report, dict):
        report = {}

    # Only the interesting fields; the body can be several KB of source paths.
    logger.warning(
        'CSP violation: directive=%s blocked_uri=%s source_file=%s '
        'line=%s blocked_by=%s',
        report.get('violated-directive') or report.get('effective-directive'),
        (report.get('blocked-uri') or '')[:200],
        report.get('source-file'),
        report.get('line-number'),
        report.get('disposition'),
        extra={'csp_report': {k: report.get(k) for k in (
            'violated-directive', 'effective-directive', 'blocked-uri',
            'document-uri', 'source-file', 'line-number', 'status-code',
            'disposition',
        )}},
    )
    return HttpResponse(status=204)


def offline_page(request):
    """Offline fallback page for PWA service worker."""
    from django.template.loader import render_to_string
    html = render_to_string('core/offline.html', request=request)
    response = HttpResponse(html, content_type='text/html; charset=utf-8')
    response['Cache-Control'] = 'no-cache'
    return response
