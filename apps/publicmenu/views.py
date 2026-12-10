from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET
from django.templatetags.static import static
from django.conf import settings

import json

from apps.analytics.services import product_sales
from apps.catalog.models import Product
from apps.catalog.reviews import latest_reviews, product_ratings, product_review_payload
from apps.core.branding import brand_name, get_site_settings
from apps.core.sanitize_html import sanitize_html
from apps.dashboard.permissions import ROLE_ORDER
from apps.orders.models import Order
from apps.orders.services import get_settings
from apps.subscriptions.services import get_current_subscription
from apps.tables.models import Table
from apps.themes.services import get_or_create_store_theme
from apps.tenants.models import Store, StoreMembership
from apps.tenants.services import is_open_now

from .account_views import current_customer, saved_addresses

UNAVAILABLE_TEMPLATES = {
    Store.Status.SUSPENDED: 'publicmenu/suspended.html',
    Store.Status.SETUP_PENDING: 'publicmenu/setup.html',
    Store.Status.ARCHIVED: 'publicmenu/suspended.html',
}


def menu_view(request, slug=None):
    """Render the public digital menu for the resolved tenant."""
    store = getattr(request, 'tenant', None)
    if store is None:
        if getattr(request, 'tenant_missing', False) or slug:
            raise Http404('فروشگاهی با این آدرس پیدا نشد.')
        raise Http404

    # Not published / suspended stores never leak menu data (PRD 7).
    if store.status != Store.Status.ACTIVE:
        template = UNAVAILABLE_TEMPLATES.get(store.status, 'publicmenu/suspended.html')
        return render(request, template, {'store': store})

    theme = get_or_create_store_theme(store)

    # Draft menus are visible only to members (preview).
    is_member = False
    if request.user.is_authenticated:
        is_member = store.memberships.filter(
            user=request.user, status=StoreMembership.Status.ACTIVE,
        ).exists()
    if not theme.published and not (is_member and request.GET.get('preview')):
        return render(request, 'publicmenu/unpublished.html', {'store': store})

    # ---- data ---------------------------------------------------------- #
    categories = list(store.categories.filter(is_active=True))
    products = (
        store.products.select_related('category')
        .filter(is_published=True)
        .order_by('sort', 'name')
    )

    grouped = [{'category': c, 'products': []} for c in categories]
    other_products = []
    category_ids = {c.pk: i for i, c in enumerate(categories)}
    for product in products:
        index = category_ids.get(product.category_id) if product.category_id else None
        if index is None:
            other_products.append(product)
        else:
            grouped[index]['products'].append(product)
    grouped = [g for g in grouped if g['products']]
    if other_products:
        grouped.append({'category': None, 'products': other_products})

    # ---- popularity: the «پرفروش‌ترین‌ها» section and the sort control --- #
    all_products = [p for g in grouped for p in g['products']]
    sales = product_sales(store)
    ratings = product_ratings(store)
    previews = latest_reviews(store, per_product=1)
    for product in all_products:
        # Stamped onto the instance only — never saved.
        product.menu_sales = sales.get(product.pk, 0)
        rating = ratings.get(product.pk)
        product.menu_rating = rating['avg'] if rating else None
        product.menu_rating_count = rating['count'] if rating else 0
        product.menu_reviews = previews.get(product.pk, [])

    # Ties keep the store's own order (``sorted`` is stable), and a product
    # nobody bought is not "best selling": the section hides itself instead
    # of showing an empty shelf.
    best_sellers = []
    if theme.show_best_sellers:
        best_sellers = [
            p for p in sorted(all_products, key=lambda item: -item.menu_sales)
            if p.menu_sales > 0
        ][:6]

    show_sort = len(all_products) >= 2

    # ---- table from QR -------------------------------------------------- #
    table = None
    token = request.GET.get('table')
    if token:
        table = store.tables.filter(qr_token=token).first()

    # ---- branding visibility (plan-gated) -------------------------------- #
    subscription = get_current_subscription(store)
    plan_can_hide_branding = bool(
        subscription and subscription.plan.limit_map.get('hide_branding')
    )
    show_branding = theme.show_branding or plan_can_hide_branding

    # ---- ordering options chosen by the store manager ------------------ #
    cfg = get_settings(store)
    method_labels = dict(Order.PaymentMethod.choices)
    type_labels = dict(Order.OrderType.choices)
    payment_methods = [
        {'value': m, 'label': method_labels[m]}
        for m in Order.PaymentMethod.values if cfg.method_enabled(m)
    ]
    order_types = [
        {'value': t, 'label': type_labels[t]}
        for t in Order.OrderType.values if cfg.type_enabled(t)
    ]

    # ---- tables selectable for table orders -------------------------------- #
    free_tables = list(store.tables.filter(status=Table.Status.AVAILABLE))
    if table is not None and all(t.pk != table.pk for t in free_tables):
        free_tables.insert(0, table)

    # Build comprehensive SEO context for the public menu (Restaurant schema)
    menu_url = request.build_absolute_uri()
    # Prepare opening hours for schema
    opening_hours = []
    for day_name, hours in store.working_hours.items():
        if hours.get('closed'):
            continue
        opening_hours.append({
            'day': day_name,
            'open': hours.get('open', '09:00'),
            'close': hours.get('close', '23:00'),
        })

    # Default image: theme cover or store logo or brand logo
    seo_image = None
    if theme.cover:
        seo_image = request.build_absolute_uri(theme.cover.url)
    elif theme.logo:
        seo_image = request.build_absolute_uri(theme.logo.url)
    elif store.logo:
        seo_image = request.build_absolute_uri(store.logo.url)
    else:
        seo_image = request.build_absolute_uri(static('vendor/brand/og-default.png'))

    # Build store-specific organization data (use getattr for optional fields)
    org_same_as = []
    instagram = getattr(store, 'instagram', '')
    twitter = getattr(store, 'twitter', '')
    linkedin = getattr(store, 'linkedin', '')
    if instagram:
        org_same_as.append(f"https://instagram.com/{instagram}")
    if twitter:
        org_same_as.append(f"https://twitter.com/{twitter}")
    if linkedin:
        org_same_as.append(f"https://linkedin.com/company/{linkedin}")

    org_logo = None
    if theme.logo:
        org_logo = request.build_absolute_uri(theme.logo.url)
    elif store.logo:
        org_logo = request.build_absolute_uri(store.logo.url)
    else:
        org_logo = request.build_absolute_uri(static('vendor/brand/logo.png'))

    static_logo_url = static('vendor/brand/logo.png')
    static_og_default_url = static('vendor/brand/og-default.png')

    menu_seo = {
        'type': 'restaurant',
        'title': f'منوی {store.name}',
        'description': f'منوی دیجیتال {store.name} — {store.city or "آدرس نامشخص"}',
        'url': menu_url,
        'image': seo_image,
        'image_alt': f'منوی {store.name}',
        'site_name': store.name,
        'twitter_card': 'summary_large_image',
        # Store-level organization data
        'organization_name': store.name,
        'organization_alternate_name': store.slug,
        'organization_url': menu_url,
        'organization_logo': org_logo,
        'organization_phone': store.phone or '',
        'organization_same_as': org_same_as,
        # Static URLs for JSON-LD
        'static_logo_url': static_logo_url,
        'static_og_default_url': static_og_default_url,
        'restaurant': {
            'name': store.name,
            'address': store.address or '',
            'phone': store.phone or '',
            'city': store.city or '',
            'price_range': '$$',
            'cuisine': store.get_business_type_display(),
            'menu_url': menu_url,
            'opening_hours': opening_hours,
        },
        'breadcrumbs': [
            {'name': brand_name(get_site_settings(request)), 'url': request.build_absolute_uri('/')},
            {'name': 'نمونه منوها', 'url': request.build_absolute_uri('/#demo')},
            {'name': store.name, 'url': menu_url},
        ],
        'json_ld_extra': [
            json.dumps({
                "@type": "Menu",
                "@id": f"{menu_url}#menu",
                "name": f"منوی {store.name}",
                "description": f"منوی کامل {store.name} با قیمت، عکس و توضیحات",
                "hasMenuSection": [
                    {
                        "@type": "MenuSection",
                        "name": g['category'].name if g['category'] else 'سایر',
                        "description": g['category'].description if g['category'] and g['category'].description else '',
                        "hasMenuItem": [
                            {
                                "@type": "MenuItem",
                                "name": p.name,
                                "description": p.description or '',
                                "offers": {
                                    "@type": "Offer",
                                    "price": str(p.effective_price),
                                    "priceCurrency": "IRR",
                                    "availability": "https://schema.org/InStock" if p.is_available else "https://schema.org/OutOfStock"
                                },
                                "image": request.build_absolute_uri(p.image.url) if p.image else None,
                            }
                            for p in g['products']
                        ]
                    }
                    for g in grouped if g['products']
                ],
                "url": menu_url,
            }, ensure_ascii=False)
        ]
    }

    context = {
        'store': store,
        'theme': theme,
        'grouped': grouped,
        'best_sellers': best_sellers,
        'show_sort': show_sort,
        'table': table,
        'open_now': is_open_now(store),
        'show_branding': show_branding,
        'preview': bool(is_member and request.GET.get('preview')),
        'footer_sections': theme.section_order or ['about', 'hours', 'contact'],
        'payment_methods': payment_methods,
        'order_types': order_types,
        'free_tables': free_tables,
        'delivery_zones': list(
            store.delivery_zones.filter(is_active=True).order_by('name')
        ),
        'order_settings': cfg,
        'reservations_enabled': cfg.reservation_enabled,
        # Signed-in customer of *this* menu (session, per store) or None.
        'customer': current_customer(request, store),
        # Saved delivery addresses of that customer — empty for guests, so
        # the checkout falls back to the plain address field.
        'saved_addresses': saved_addresses(request, store),
        'menu_seo': menu_seo,
    }
    return render(request, 'publicmenu/menu.html', context)


def about_view(request, slug=None):
    """Public «درباره ما» page: the store's rich text plus its team cards.

    Everything a member typed in the panel passes through the whitelist
    sanitiser first, and only members who ticked «نمایش» are listed.
    """
    store = getattr(request, 'tenant', None)
    if store is None:
        if getattr(request, 'tenant_missing', False) or slug:
            raise Http404('فروشگاهی با این آدرس پیدا نشد.')
        raise Http404

    if store.status != Store.Status.ACTIVE:
        template = UNAVAILABLE_TEMPLATES.get(store.status, 'publicmenu/suspended.html')
        return render(request, template, {'store': store})

    theme = get_or_create_store_theme(store)

    is_member = False
    if request.user.is_authenticated:
        is_member = store.memberships.filter(
            user=request.user, status=StoreMembership.Status.ACTIVE,
        ).exists()
    preview = bool(is_member and request.GET.get('preview'))
    if not theme.published and not preview:
        return render(request, 'publicmenu/unpublished.html', {'store': store})

    about_html = sanitize_html(store.about_rich)

    team = [
        membership
        for membership in store.memberships.select_related('user').filter(
            status=StoreMembership.Status.ACTIVE,
        )
        if membership.show_on_menu
    ]
    role_order = {role: index for index, role in enumerate(ROLE_ORDER)}
    team.sort(key=lambda m: (role_order.get(m.role, len(role_order)), m.joined_at))

    # Nothing to show yet → the menu itself is the front door.
    if not about_html and not team and not store.description:
        return redirect('menu_page', slug=store.slug)

    subscription = get_current_subscription(store)
    show_branding = theme.show_branding or bool(
        subscription and subscription.plan.limit_map.get('hide_branding')
    )

    return render(request, 'publicmenu/about.html', {
        'store': store,
        'theme': theme,
        'about_html': about_html,
        'team': team,
        'open_now': is_open_now(store),
        'preview': preview,
        'show_branding': show_branding,
        'menu_url': reverse('menu_page', args=[store.slug]),
        'contact_enabled': theme.show_contact,
    })


@require_GET
def product_reviews_view(request, product_id, slug=None):
    """JSON for the «همهٔ نظرات» dialog: summary plus every visible review.

    Tenant-scoped through the same middleware as the menu; a hidden (moderated)
    review never reaches this payload.
    """
    store = getattr(request, 'tenant', None)
    if store is None or store.status != Store.Status.ACTIVE:
        raise Http404('فروشگاهی با این آدرس پیدا نشد.')
    product = store.products.filter(pk=product_id, is_published=True).first()
    if product is None:
        raise Http404('محصولی با این شناسه پیدا نشد.')
    return JsonResponse(product_review_payload(product))
