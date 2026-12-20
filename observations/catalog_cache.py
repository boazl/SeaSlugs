"""A short-lived cache for the visitor-independent part of /catalog.js (config.views._build_catalog_base).

Why: crawlers (OAI-SearchBot on 19/12/2026, a mobile-Chrome crawler on 16/12/2026) loaded the gallery many times in
parallel; each load rebuilt the whole ~0.5 MB catalogue, the two gunicorn threads stayed busy and Render's 5-second
/healthz check timed out, so Render restarted the service.

Rules:
- The shared part is kept for settings.CATALOG_CACHE_SECONDS (60 by default; 0 = no cache, as in the test suite).
- The per-visitor part (data['viewer'], data['my_ratings']) is never cached: config.views adds it per request.
- Saving or deleting any observations model empties the cache at once, so a manager's edit shows on the next load.
  The per-environment logs written on every visit (ActivityEvent, DailyPageView, DailyVisitor) and the rating rows
  do not -- otherwise every visit would empty it; ratings and view counts may lag by up to the cache time.
- The cache is per process (Django's default local-memory cache): the Mac and the live site never share it.
"""
from django.conf import settings
from django.core.cache import cache

CACHE_KEY = 'seaslugs-catalog-base'
DEFAULT_SECONDS = 60
# models written on ordinary visits: they never change the catalogue's species, cards or taxa
IGNORED_MODELS = {'ActivityEvent', 'DailyPageView', 'DailyVisitor', 'MediaRating'}


def cache_seconds():
    return getattr(settings, 'CATALOG_CACHE_SECONDS', DEFAULT_SECONDS)


def catalog_base(build):
    """The cached result of build(), rebuilt when missing or after cache_seconds()."""
    seconds = cache_seconds()
    if seconds <= 0:
        return build()
    data = cache.get(CACHE_KEY)
    if data is None:
        data = build()
        cache.set(CACHE_KEY, data, seconds)
    return data


def invalidate(sender=None, **kwargs):
    if sender is not None and sender.__name__ in IGNORED_MODELS:
        return
    cache.delete(CACHE_KEY)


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
