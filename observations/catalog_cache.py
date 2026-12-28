"""A short-lived cache for the visitor-independent part of /catalog.js (config.views._build_catalog_base).

Why: crawlers (OAI-SearchBot on 19/12/2026, a mobile-Chrome crawler on 16/12/2026) loaded the gallery many times in
parallel; each load rebuilt the whole ~0.5 MB catalogue, the two gunicorn threads stayed busy and Render's 5-second
/healthz check timed out, so Render restarted the service.

Rules:
- The shared part is kept for settings.CATALOG_CACHE_SECONDS (60 by default; 0 = no cache, as in the test suite).
- The per-visitor part (data['viewer'], data['my_ratings']) is never cached: config.views adds it per request.
- Saving or deleting any observations model empties the cache at once, so a manager's edit shows on the next load
  (also /sitemap.xml and the anonymous copies of the species / taxon pages, observations/page_cache.py).
  The per-environment logs written on every visit (ActivityEvent, DailyPageView, DailyVisitor) and the rating rows
  do not -- otherwise every visit would empty it; ratings and view counts may lag by up to the cache time.
- The cache is per process (Django's default local-memory cache): the Mac and the live site never share it.
"""
from django.conf import settings
from django.core.cache import cache

CACHE_KEY = 'seaslugs-catalog-base'
TEXT_KEY = 'seaslugs-catalog-base-text'
SITEMAP_KEY = 'seaslugs-sitemap'
# other catalogue-derived values kept with the same lifetime and emptied together (cached_value)
VALUE_KEYS = ('seaslugs-gallery-areas',)
DEFAULT_SECONDS = 60
# models written on ordinary visits: they never change the catalogue's species, cards or taxa
IGNORED_MODELS = {'ActivityEvent', 'DailyPageView', 'DailyVisitor', 'MediaRating'}


def cache_seconds():
    return getattr(settings, 'CATALOG_CACHE_SECONDS', DEFAULT_SECONDS)


def catalog_base_text(build):
    """The visitor-independent part of /catalog.js already serialised: '{"species": ..., "taxa": {...}' -- the
    JSON object without its closing brace, the same text as before the cache -- so a cached load does not re-serialise ~0.5 MB.
    config.views appends the per-visitor keys and the closing brace."""
    import json

    def serialise():
        text = json.dumps(build(), ensure_ascii=False).replace('<', '\u003c')
        assert text.endswith('}') and text != '{}'
        return text[:-1]
    seconds = cache_seconds()
    if seconds <= 0:
        return serialise()
    text = cache.get(TEXT_KEY)
    if text is None:
        text = serialise()
        cache.set(TEXT_KEY, text, seconds)
    return text


def cached_value(key, build):
    """build() kept under key for cache_seconds() (0 = built every time); emptied by invalidate (key must be listed in
    VALUE_KEYS). The local-memory cache pickles the value, so every caller gets its own copy."""
    assert key in VALUE_KEYS, key
    seconds = cache_seconds()
    if seconds <= 0:
        return build()
    value = cache.get(key)
    if value is None:
        value = build()
        cache.set(key, value, seconds)
    return value


def cached_sitemap(view):
    """Wraps django.contrib.sitemaps' view: the rendered /sitemap.xml is kept SITEMAP_CACHE_SECONDS (300; 0 in the
    tests) and emptied with the catalogue cache. Only plain GETs without a query string are cached."""
    from functools import wraps
    from django.http import HttpResponse

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        seconds = getattr(settings, 'SITEMAP_CACHE_SECONDS', 300)
        if seconds <= 0 or request.method != 'GET' or request.META.get('QUERY_STRING'):
            return view(request, *args, **kwargs)
        stored = cache.get(SITEMAP_KEY)
        if stored is None:
            response = view(request, *args, **kwargs)
            if hasattr(response, 'render'):
                response.render()
            if response.status_code != 200:
                return response
            stored = (response.content, response['Content-Type'])
            cache.set(SITEMAP_KEY, stored, seconds)
        return HttpResponse(stored[0], content_type=stored[1])
    return wrapper


def invalidate(sender=None, **kwargs):
    if sender is not None and sender.__name__ in IGNORED_MODELS:
        return
    cache.delete_many([CACHE_KEY, TEXT_KEY, SITEMAP_KEY, *VALUE_KEYS])
    # and every stored copy of the public species / taxon pages (observations/page_cache.py)
    from .page_cache import bump_version
    bump_version()


def connect():
    """Called from ObservationsConfig.ready(): every observations model's save / delete empties the cache."""
    from django.apps import apps
    from django.db.models.signals import post_delete, post_save, m2m_changed
    for model in apps.get_app_config('observations').get_models():
        if model.__name__ in IGNORED_MODELS:
            continue
        uid = f'catalog-cache-{model._meta.label}'
        post_save.connect(invalidate, sender=model, dispatch_uid=uid + '-save')
        post_delete.connect(invalidate, sender=model, dispatch_uid=uid + '-delete')
    m2m_changed.connect(invalidate, dispatch_uid='catalog-cache-m2m')
