"""A per-IP request limit, so one client cannot take the live site's single 0.5-CPU instance.

Why: on 20-21/12/2026 a vulnerability scanner sent dozens of requests in a few seconds (login, admin, /api/schema/,
.map files, catalog.js, sitemap.xml); the CPU was saturated, Render's 5-second /healthz check got no answer for
~30 s and Render restarted the service (also the 5xx errors in Google Search Console).

Rules:
- Counts only "page" requests from one client IP (activity.client_ip: the first X-Forwarded-For address on Render).
  Not counted: /healthz, /robots.txt, /admin/ (the owner's transfer tools), static and media files, photos,
  ratings / view counts / local videos of an observation, and any file path except /catalog.js and /sitemap.xml.
- More than THROTTLE_REQUESTS counted requests in THROTTLE_WINDOW_SECONDS -> that IP gets 429 (Retry-After) for
  THROTTLE_BLOCK_SECONDS. Search engines' own crawlers (Googlebot, bingbot ...) are never blocked.
- On by default on the live site only (THROTTLE_ENABLED = PRODUCTION); the Mac and the test suite run without it.
- Per process (Django's local-memory cache), never persisted, never transferred.
"""
import logging
import re
import time

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse

logger = logging.getLogger('seaslugs.throttle')

EXEMPT_PREFIXES = ('/healthz', '/robots.txt', '/admin/', '/static/', '/media/', '/favicon')
COUNTED_FILES = ('/catalog.js', '/sitemap.xml')
OBSERVATION_ASSET = re.compile(r'^/observations/\d+/(photo|rating|viewed|local-video)/')
FILE_PATH = re.compile(r'\.[A-Za-z0-9]{1,5}$')
SEARCH_ENGINE_AGENTS = re.compile(r'Googlebot|Google-InspectionTool|bingbot|Applebot|DuckDuckBot|YandexBot', re.I)

MESSAGE = ('יותר מדי בקשות בזמן קצר. נסו שוב בעוד דקה.\n'
           'Too many requests in a short time. Please try again in a minute.\n')


def limits():
    return (getattr(settings, 'THROTTLE_REQUESTS', 30), getattr(settings, 'THROTTLE_WINDOW_SECONDS', 10),
            getattr(settings, 'THROTTLE_BLOCK_SECONDS', 60))


def is_counted(request):
    path = request.path
    if path.startswith(EXEMPT_PREFIXES) or OBSERVATION_ASSET.match(path):
        return False
    if path in COUNTED_FILES:
        return True
    return not FILE_PATH.search(path)


def too_many(ip, now=None):
    """Counts one request from ip; True when ip is (now) blocked."""
    allowed, window, block = limits()
    if cache.get(f'throttle-block:{ip}'):
        return True
    now = time.time() if now is None else now
    key = f'throttle:{ip}:{int(now // window)}'
    cache.add(key, 0, window * 2)
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, window * 2)
        count = 1
    if count > allowed:
        cache.set(f'throttle-block:{ip}', True, block)
        logger.warning('throttle: blocked %s for %ss after %s requests in %ss', ip, block, count, window)
        return True
    return False


class ThrottleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(settings, 'THROTTLE_ENABLED', False) and is_counted(request) \
                and not SEARCH_ENGINE_AGENTS.search(request.META.get('HTTP_USER_AGENT', '')):
            from .activity import client_ip
            ip = client_ip(request)
            if ip and too_many(ip):
                response = HttpResponse(MESSAGE, content_type='text/plain; charset=utf-8', status=429)
                response['Retry-After'] = str(limits()[2])
                response['Cache-Control'] = 'no-store'
                return response
        return self.get_response(request)
