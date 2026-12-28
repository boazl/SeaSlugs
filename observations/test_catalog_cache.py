"""Server load under crawler bursts (Render health-check failures of 16/12/2026 and 19/12/2026)."""
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings

import config.views
from .models import ActivityEvent, Species
from .test_seo import SeoFixture


def catalog_data_text(client):
    return client.get('/catalog.js').content.decode()


class GunicornThreadsTests(TestCase):
    """start.sh runs one gunicorn worker with at least 8 threads, so a crawler's parallel requests cannot occupy
    every thread and leave Render's 5-second /healthz check waiting in the queue (it had 2 threads)."""

    def test_start_script_has_one_worker_and_at_least_eight_threads(self):
        text = (Path(settings.BASE_DIR) / 'start.sh').read_text()
        command = [line for line in text.splitlines() if line.startswith('exec gunicorn')]
        self.assertEqual(len(command), 1)
        self.assertIn('--workers 1 ', command[0])
        threads = int(re.search(r'--threads (\d+)', command[0]).group(1))
        self.assertGreaterEqual(threads, 8)

    def test_health_check_stays_trivial(self):
        response = self.client.get('/healthz')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})


class RobotsRatingEndpointsTests(SeoFixture):
    """robots.txt keeps crawlers away from the per-observation rating and view-count endpoints the gallery's script
    calls (OAI-SearchBot fired dozens per page in parallel), without blocking any public page or photo."""

    def rules(self):
        return [line.split(': ', 1)[1] for line in self.client.get('/robots.txt').content.decode().splitlines()
                if line.startswith('Disallow: ')]

    def test_rating_and_viewed_endpoints_are_disallowed(self):
        rules = self.rules()
        self.assertIn('/observations/*/rating/', rules)
        self.assertIn('/observations/*/viewed/', rules)

    def test_the_wildcard_rules_match_only_those_endpoints(self):
        patterns = [re.compile('^' + re.escape(rule).replace(r'\*', '[^/]+')) for rule in self.rules() if '*' in rule]
        self.assertTrue(patterns)
        for path in ('/observations/12/rating/', '/observations/7/viewed/'):
            self.assertTrue(any(p.match(path) for p in patterns), path)
        for path in ('/observations/5/photo/', '/observations/trips/', '/species/x/', '/catalog.js', '/'):
            self.assertFalse(any(p.match(path) for p in patterns), path)


@override_settings(CATALOG_CACHE_SECONDS=60)
class CatalogCacheTests(SeoFixture):
    """/catalog.js keeps its visitor-independent part for CATALOG_CACHE_SECONDS: repeated loads build it once; any
    save or delete of catalogue data empties the cache at once; the visit / rating logs do not; the viewer and his own
    stars are always per request; with 0 seconds (the test suite's default) nothing is cached."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def build_spy(self):
        return mock.patch('config.views._build_catalog_base', wraps=config.views._build_catalog_base)

    def test_repeated_loads_build_the_catalogue_once(self):
        with self.build_spy() as spy:
            first = catalog_data_text(self.client)
            for _ in range(4):
                self.assertEqual(catalog_data_text(self.client), first)
        self.assertEqual(spy.call_count, 1)
        self.assertIn('Chromodoris annae', first)

    def test_saving_a_species_shows_on_the_next_load(self):
        catalog_data_text(self.client)
        species = Species.objects.get(pk=self.species.pk)
        species.name_en = 'Annes chromodoris renamed'
        species.save()
        self.assertIn('Annes chromodoris renamed', catalog_data_text(self.client))

    def test_deleting_catalogue_data_empties_the_cache(self):
        with self.build_spy() as spy:
            catalog_data_text(self.client)
            self.area.delete()
            catalog_data_text(self.client)
        self.assertEqual(spy.call_count, 2)

    def test_visit_log_rows_keep_the_cache(self):
        with self.build_spy() as spy:
            catalog_data_text(self.client)
            ActivityEvent.objects.create(kind=ActivityEvent.Kind.LOGIN, public=False)
            catalog_data_text(self.client)
        self.assertEqual(spy.call_count, 1)

    def test_the_viewer_is_per_request_even_from_the_cache(self):
        anonymous = catalog_data_text(self.client)
        self.assertIn('"viewer": null', anonymous)
        member = User.objects.create_user('diver', password='pw-123456')
        self.client.force_login(member)
        signed_in = catalog_data_text(self.client)  # the user row is not an observations model: the cache stays
        self.assertNotIn('"viewer": null', signed_in)
        self.assertIn('Chromodoris annae', signed_in)

    @override_settings(CATALOG_CACHE_SECONDS=0)
    def test_zero_seconds_builds_every_time(self):
        with self.build_spy() as spy:
            catalog_data_text(self.client)
            catalog_data_text(self.client)
        self.assertEqual(spy.call_count, 2)

    def test_cached_output_matches_an_uncached_build(self):
        cached = catalog_data_text(self.client)
        cached = catalog_data_text(self.client)
        with override_settings(CATALOG_CACHE_SECONDS=0):
            fresh = catalog_data_text(self.client)
        self.assertEqual(cached, fresh)


@override_settings(SITEMAP_CACHE_SECONDS=300)
class SitemapCacheTests(SeoFixture):
    """/sitemap.xml is kept SITEMAP_CACHE_SECONDS (0 in the test suite) and emptied by any catalogue save."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def test_a_stored_sitemap_is_served_without_rebuilding(self):
        first = self.client.get('/sitemap.xml')
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first['Content-Type'].startswith('application/xml'))
        self.assertIsNotNone(cache.get('seaslugs-sitemap'))
        # a change that sends no save signal is not seen until the cache expires: proof the stored copy is served
        from .models import SpeciesArea
        SpeciesArea.objects.filter(pk=self.area.pk).update(slug='changed-without-signal')
        second = self.client.get('/sitemap.xml')
        self.assertEqual(second.content, first.content)
        self.assertNotIn('changed-without-signal', second.content.decode())

    def test_a_save_empties_the_stored_sitemap(self):
        self.client.get('/sitemap.xml')
        self.assertIsNotNone(cache.get('seaslugs-sitemap'))
        Species.objects.get(pk=self.species.pk).save()
        self.assertIsNone(cache.get('seaslugs-sitemap'))

    def test_a_query_string_is_never_cached(self):
        self.client.get('/sitemap.xml?x=1')
        self.assertIsNone(cache.get('seaslugs-sitemap'))


class CatalogCacheDefaultTests(TestCase):
    """The test suite itself runs with the cache off (config/settings.py), so no test sees another's catalogue."""

    def test_suite_default_is_zero(self):
        self.assertEqual(settings.CATALOG_CACHE_SECONDS, 0)
        self.assertEqual(settings.SITEMAP_CACHE_SECONDS, 0)


@override_settings(CATALOG_CACHE_SECONDS=60, PAGE_CACHE_SECONDS=0)
class GalleryAreasCacheTests(SeoFixture):
    """views.gallery_areas (every family / order page, the home page, the sitemap) is kept with the catalogue: a crawler
    walking the family and order pages (28/12/2026, 100% CPU) built it once per page. Built once, emptied by any
    catalogue save, and each call gets its own copies (callers annotate them)."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def spy(self):
        import observations.views as views
        return mock.patch.object(views, '_build_gallery_areas', wraps=views._build_gallery_areas)

    def test_family_and_order_pages_build_it_once(self):
        with self.spy() as spy:
            self.assertEqual(self.client.get(f'/family/{self.family.name}/').status_code, 200)
            self.assertEqual(self.client.get(f'/order/{self.order.pk}/').status_code, 200)
            self.assertEqual(self.client.get(f'/family/{self.family.name}/').status_code, 200)
        self.assertEqual(spy.call_count, 1)

    def test_a_save_empties_it(self):
        from .views import gallery_areas
        with self.spy() as spy:
            gallery_areas()
            Species.objects.get(pk=self.species.pk).save()
            gallery_areas()
        self.assertEqual(spy.call_count, 2)

    def test_each_call_gets_its_own_copies(self):
        from .views import gallery_areas
        first = gallery_areas()
        first[0].observation_count = 999
        second = gallery_areas()
        self.assertIsNot(first[0], second[0])
        self.assertNotEqual(second[0].observation_count, 999)
        self.assertEqual(second[0].taxon_family.name, self.family.name)
