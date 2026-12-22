"""A short-lived copy of the public species / genus / family / order pages for anonymous visitors.

Why: on 22/12/2026 a species page shared on Facebook drew Facebook's link-preview crawler and the first visitors from
the app within a minute; every request rendered the page again, the 0.5-CPU instance hit ~95% and Render's /healthz
check went unanswered for ~50 s. The pages are the same for every anonymous visitor, so one rendering can serve them.

Rules:
- Only a GET from an anonymous visitor with no session or messages cookie (nothing personal on the page: no
  manager buttons, no notices). Signed-in visitors always get a fresh page.
- The copy is keyed by the page address (query included), the page's language (i18n.get_lang: ?lang=, the language
  cookie or the browser) and the analytics opt-out cookie (the Google Analytics snippet is skipped for it).
- Tracking parameters added by other sites (fbclid, gclid, utm_* ...) are dropped from the request before the page
  is rendered: they change nothing on the page, and each Facebook click carries a different fbclid.
- Kept PAGE_CACHE_SECONDS (300; 0 = off, as in the test suite) in its own local-memory cache ('pages'); any save or
  delete of catalogue data empties all copies at once (catalog_cache.invalidate bumps the version).
- The CSRF token in the page (the photo lightbox's hidden field, used by the rating / view-count requests) is never
  shared: the stored copy holds a placeholder, and every served copy gets the visitor's own token (get_token, which
  also sets his csrftoken cookie), so his ratings and view counts still pass Django's CSRF check.
- Only 200 answers are kept; redirects (renamed species, 301) and 404s are not. Middleware (the visit counter, the
  language cookie, Vary) still runs on every request.
"""
import hashlib
import re
from functools import wraps

from django.conf import settings
from django.core.cache import caches
from django.http import HttpResponse

VERSION_KEY = 'seaslugs-pages-version'
TRACKING_PARAMS = {'fbclid', 'gclid', 'gbraid', 'wbraid', 'msclkid', 'igshid', 'mc_cid', 'mc_eid', 'yclid'}
KEPT_HEADERS = ('Content-Type', 'Content-Language', 'X-Robots-Tag', 'Link')
CSRF_FIELD = re.compile(rb'(name="csrfmiddlewaretoken" value=")[^"]*(")')
CSRF_PLACEHOLDER = b'__SEASLUGS_CSRF_TOKEN__'


def page_cache():
    return caches['pages']


def cache_seconds():
    return getattr(settings, 'PAGE_CACHE_SECONDS', 300)


def version():
    return page_cache().get_or_set(VERSION_KEY, 1, None)


def bump_version():
    cache = page_cache()
    try:
        cache.incr(VERSION_KEY)
    except ValueError:
        cache.set(VERSION_KEY, 2, None)


def is_tracking(name):
    return name.lower() in TRACKING_PARAMS or name.lower().startswith('utm_')


def strip_tracking(request):
    """Removes other sites' tracking parameters from request.GET / QUERY_STRING (the page never uses them)."""
    if not any(is_tracking(name) for name in request.GET):
        return
    params = request.GET.copy()
    for name in list(params):
        if is_tracking(name):
            del params[name]
    params._mutable = False
    request.GET = params
    request.META['QUERY_STRING'] = params.urlencode()


def is_cacheable(request):
    if cache_seconds() <= 0 or request.method != 'GET':
        return False
    if request.COOKIES.get(settings.SESSION_COOKIE_NAME) or request.COOKIES.get('messages'):
        return False
    return not request.user.is_authenticated


def cache_key(request):
    from .i18n import get_lang
    opted_out = request.COOKIES.get('exclude_analytics') == '1'
    raw = f'{version()}|{get_lang(request)}|{int(opted_out)}|{request.get_full_path()}'
    return 'page:' + hashlib.sha256(raw.encode()).hexdigest()


def cached_public_page(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_cacheable(request):
            return view(request, *args, **kwargs)
        strip_tracking(request)
        key = cache_key(request)
        stored = page_cache().get(key)
        if stored is None:
            response = view(request, *args, **kwargs)
            if response.status_code != 200 or response.cookies or getattr(response, 'streaming', False):
                return response
            content = CSRF_FIELD.sub(rb'\1' + CSRF_PLACEHOLDER + rb'\2', response.content)
            stored = (content, {h: response[h] for h in KEPT_HEADERS if response.has_header(h)})
            page_cache().set(key, stored, cache_seconds())
            return response
        content, headers = stored
        if CSRF_PLACEHOLDER in content:
            from django.middleware.csrf import get_token
            content = content.replace(CSRF_PLACEHOLDER, get_token(request).encode())
        response = HttpResponse(content)
        for name, value in headers.items():
            response[name] = value
        return response
    return wrapper
