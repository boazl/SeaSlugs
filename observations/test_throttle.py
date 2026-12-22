"""Per-IP request limit (observations/throttle.py): more than THROTTLE_REQUESTS page requests from one IP in
THROTTLE_WINDOW_SECONDS -> 429 with Retry-After for THROTTLE_BLOCK_SECONDS. Not counted: /healthz, /robots.txt,
/admin/, static / media files, an observation's photo / rating / viewed / local-video, other file paths
(but /catalog.js and /sitemap.xml are counted). Search-engine crawlers are never blocked; other IPs are not affected.
Off unless THROTTLE_ENABLED (live site only; the Mac and the test suite run without it)."""
import logging

from django.conf import settings
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from .throttle import is_counted

LIMITS = dict(THROTTLE_ENABLED=True, THROTTLE_REQUESTS=5, THROTTLE_WINDOW_SECONDS=10, THROTTLE_BLOCK_SECONDS=60)
SCANNER = {'HTTP_X_FORWARDED_FOR': '203.0.113.7, 10.0.0.1',
           'HTTP_USER_AGENT': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/133.0.0.0 Safari/537.36'}


class ThrottleFixture(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        logger = logging.getLogger('seaslugs.throttle')
        logger.disabled = True
        self.addCleanup(setattr, logger, 'disabled', False)

    def hit(self, path='/robots-free-page/', **extra):
        return self.client.get(path, **{**SCANNER, **extra})


@override_settings(**LIMITS)
class ThrottleBlocksABurstTests(ThrottleFixture):
    def test_the_request_after_the_limit_gets_429_with_retry_after(self):
        for _ in range(5):
            self.assertNotEqual(self.hit('/news/').status_code, 429)
        response = self.hit('/news/')
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response['Retry-After'], '60')
        self.assertIn('Too many requests', response.content.decode())

    def test_a_block_writes_one_line_to_the_log(self):
        logger = logging.getLogger('seaslugs.throttle')
        logger.disabled = False
        with self.assertLogs('seaslugs.throttle', 'WARNING') as logs:
            for _ in range(8):
                self.hit('/news/')
        self.assertEqual(len(logs.output), 1)
        self.assertIn('203.0.113.7', logs.output[0])

    def test_a_blocked_ip_stays_blocked_on_every_page(self):
        for _ in range(6):
            self.hit('/news/')
        self.assertEqual(self.hit('/forum/').status_code, 429)
        self.assertEqual(self.hit('/catalog.js').status_code, 429)

    def test_another_ip_is_not_affected(self):
        for _ in range(6):
            self.hit('/news/')
        other = self.client.get('/news/', HTTP_X_FORWARDED_FOR='198.51.100.9')
        self.assertNotEqual(other.status_code, 429)

    def test_health_check_answers_even_for_a_blocked_ip(self):
        for _ in range(6):
            self.hit('/news/')
        self.assertEqual(self.hit('/healthz').status_code, 200)

    def test_search_engines_are_never_blocked(self):
        for _ in range(12):
            response = self.hit('/news/', HTTP_USER_AGENT='Mozilla/5.0 (compatible; Googlebot/2.1)')
        self.assertNotEqual(response.status_code, 429)

    def test_uncounted_paths_do_not_use_up_the_limit(self):
        for _ in range(20):
            self.hit('/healthz')
            self.hit('/robots.txt')
        self.assertNotEqual(self.hit('/news/').status_code, 429)


@override_settings(**{**LIMITS, 'THROTTLE_ENABLED': False})
class ThrottleOffTests(ThrottleFixture):
    def test_nothing_is_blocked_when_disabled(self):
        for _ in range(12):
            response = self.hit('/news/')
        self.assertNotEqual(response.status_code, 429)



class CountedPathsTests(SimpleTestCase):
    def test_which_paths_count(self):
        rf = RequestFactory()
        counted = ('/', '/news/', '/species/x/', '/observations/login/', '/api/schema/', '/catalog.js',
                   '/sitemap.xml', '/observations/12/')
        not_counted = ('/healthz', '/robots.txt', '/admin/', '/admin/table-transfer/', '/static/app.css',
                       '/media/a.jpg', '/observations/5/photo/', '/observations/5/rating/', '/observations/5/viewed/',
                       '/observations/5/local-video/', '/app.js', '/app.js.map', '/styles.css')
        for path in counted:
            self.assertTrue(is_counted(rf.get(path)), path)
        for path in not_counted:
            self.assertFalse(is_counted(rf.get(path)), path)


class ThrottleDefaultTests(SimpleTestCase):
    def test_the_test_suite_runs_without_the_limit(self):
        self.assertFalse(settings.THROTTLE_ENABLED)


class MiddlewareOrderTests(SimpleTestCase):
    def test_throttle_runs_before_sessions_and_the_database(self):
        order = settings.MIDDLEWARE
        self.assertLess(order.index('observations.throttle.ThrottleMiddleware'),
                        order.index('django.contrib.sessions.middleware.SessionMiddleware'))
