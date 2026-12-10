"""Shared pagination helpers for dashboard list views."""

from django.core.paginator import Paginator

PER_PAGE_CHOICES = (10, 20, 30, 50, 100)
DEFAULT_PER_PAGE = 20


def _page_links(paginator, number):
    last = paginator.num_pages
    pages = set([1, last, number, number - 1, number + 1])
    pages = [p for p in pages if 1 <= p <= last]
    links = []
    previous = 0
    for page in sorted(pages):
        if previous and page - previous > 1:
            links.append(None)
        links.append(page)
        previous = page
    return links


def get_per_page(request, default=DEFAULT_PER_PAGE):
    raw = request.GET.get('per_page') or request.POST.get('per_page') or ''
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value in PER_PAGE_CHOICES else default


def paginate_queryset(queryset, request, default=DEFAULT_PER_PAGE):
    per_page = get_per_page(request, default)
    page_obj = Paginator(queryset, per_page).get_page(request.GET.get('page'))
    return page_obj, _page_links(page_obj.paginator, page_obj.number), per_page
