"""Anonymous copies of the species / genus / family / order pages (observations/page_cache.py): kept
PAGE_CACHE_SECONDS for a GET from an anonymous visitor without session / messages cookies; keyed by address, language
and the analytics opt-out cookie; tracking parameters (fbclid, utm_* ...) dropped before rendering; emptied by any
catalogue save; signed-in visitors always get a fresh page; the CSRF token is never shared -- each served copy carries
the visitor's own, so his ratings still pass the CSRF check; only 200 answers are kept; 0 seconds (the test suite's
default) keeps nothing."""
import re

from django.conf import settings
from django.core.cache import caches
from django.test import Client, TestCase, override_settings

from .models import Sample, Species, SpeciesArea
from .test_seo import SeoFixture

TOKEN = re.compile(r'name="csrfmiddlewaretoken" value="([^"]*)"')


@override_settings(PAGE_CACHE_SECONDS=300)
class PageCacheTests(SeoFixture):
    def setUp(self):
        super().setUp()
        caches['pages'].clear()
        self.addCleanup(caches['pages'].clear)
        self.url = f'/species/{self.area.slug}/'

    def change_without_signal(self, text):
        # an edit that sends no save signal is not seen while the copy is kept: proof that the copy is served
        Species.objects.filter(pk=self.species.pk).update(description_he=text)

    def test_an_anonymous_visitor_gets_the_stored_copy(self):
        first = self.page(self.url)
        self.change_without_signal('תיאור חדש בלי אות שמירה')
        second = self.page(self.url)
        self.assertNotIn('תיאור חדש בלי אות שמירה', second)
        self.assertEqual(TOKEN.sub('', second), TOKEN.sub('', first))  # the same page, each with its own token

    def test_all_four_page_kinds_are_kept(self):
        for url in (self.url, f'/genus/{self.genus.name}/', f'/family/{self.family.name}/', f'/order/{self.order.pk}/'):
            caches['pages'].clear()
            self.page(url)
            self.assertEqual(len([k for k in caches['pages']._cache if 'page:' in k]), 1, url)

    def test_a_save_shows_on_the_next_load(self):
        self.page(self.url)
        species = Species.objects.get(pk=self.species.pk)
        species.description_he = 'תיאור שנשמר'
        species.save()
        self.assertIn('תיאור שנשמר', self.page(self.url))

    def test_a_signed_in_visitor_always_gets_a_fresh_page(self):
        self.page(self.url)
        self.change_without_signal('תיאור חדש למחוברים')
        self.client.force_login(self.owner)
        self.assertIn('תיאור חדש למחוברים', self.page(self.url))

    def test_a_visitor_with_a_session_cookie_gets_a_fresh_page(self):
        self.page(self.url)
        self.change_without_signal('תיאור עם עוגיית מושב')
        self.client.cookies[settings.SESSION_COOKIE_NAME] = 'x'
        self.assertIn('תיאור עם עוגיית מושב', self.page(self.url))

    def test_languages_are_kept_apart(self):
        hebrew = self.page(self.url)
        english = self.page(self.url + '?lang=en')
        self.assertNotEqual(hebrew, english)
        self.assertIn('lang="en"', english)

    def test_the_analytics_opt_out_is_kept_apart(self):
        normal = self.page(self.url)
        self.client.cookies['exclude_analytics'] = '1'
        opted_out = self.page(self.url)
        self.assertIn('googletagmanager', normal)
        self.assertNotIn('googletagmanager', opted_out)

    def test_tracking_parameters_are_dropped(self):
        first = self.page(self.url)
        tracked = self.page(self.url + '?fbclid=IwZXh0-abc&utm_source=facebook')
        self.assertNotIn('IwZXh0-abc', tracked)
        self.assertNotIn('utm_source', tracked)
        self.assertEqual(TOKEN.sub('', tracked), TOKEN.sub('', first))

    def test_other_parameters_are_kept_apart(self):
        self.page(self.url)
        self.change_without_signal('תיאור עם פרמטר')
        self.assertIn('תיאור עם פרמטר', self.page(self.url + '?play=1'))

    def test_a_404_is_not_kept(self):
        self.assertEqual(self.client.get('/species/no-such-species/').status_code, 404)
        self.assertEqual([k for k in caches['pages']._cache if 'page:' in k], [])

    def test_every_served_copy_carries_the_visitors_own_csrf_token(self):
        first = self.client.get(self.url).content.decode()
        self.assertTrue(TOKEN.search(first))
        visitor = Client(enforce_csrf_checks=True)
        served = visitor.get(self.url)
        html = served.content.decode()
        self.assertNotIn('__SEASLUGS_CSRF_TOKEN__', html)
        token = TOKEN.search(html).group(1)
        self.assertTrue(token)
        self.assertIn('csrftoken', visitor.cookies)
        sample = Sample.objects.filter(species=self.species).first()
        response = visitor.post(f'/observations/{sample.pk}/viewed/', {'media': 'video'}, HTTP_X_CSRFTOKEN=token)
        self.assertNotEqual(response.status_code, 403)

    @override_settings(PAGE_CACHE_SECONDS=0)
    def test_zero_seconds_keeps_nothing(self):
        self.page(self.url)
        self.change_without_signal('תיאור בלי מטמון')
        self.assertIn('תיאור בלי מטמון', self.page(self.url))


class PageCacheDefaultTests(TestCase):
    def test_suite_default_is_zero(self):
        self.assertEqual(settings.PAGE_CACHE_SECONDS, 0)
