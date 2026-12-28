from unittest.mock import patch
from uuid import uuid4
from xml.etree import ElementTree

from django.contrib.auth.models import User
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from .models import Country, DiveTrip, Region, Sample, Sea, Species, SpeciesArea
from .species_redirects import HISTORICAL_SPECIES_REDIRECTS, validate_mappings


OLD = 'diniatys-dentifer-phillipines-indo-pacific'
CURRENT = 'diniatys-dentifer-phillipines-indo-pacific-south-china-sea'
# The one redirect added after the 37 verified on 2026-10-08: the duplicate "Coryphellina sp. B"
# page that migration 0062 merged into the "sp. B" population's page.
MERGED = 'coryphellina-sp-b-phillipines-indo-pacific-south-china-sea-2'
UNRESOLVED = ('doto-sp', 'eubranchus-mandapamensis', 'nakamigawaia-sp', 'tenellia-sp')


class MappingValidationTests(SimpleTestCase):
    def record(self, old='old-area', current='current-area', sample_id=None):
        return {'old_slug': old, 'current_slug': current,
                'sample_transfer_id': sample_id or str(uuid4())}

    def test_manifest_has_only_the_37_approved_sources_plus_the_merged_page_and_no_unresolved_species(self):
        # 37 approved sources, the merged page, and (2026-10-15) Hexabranchus sanguineus' Israel Red Sea
        # page, whose only observation moved to the Sinai area (Tiran) -- flagged as 404 by Search Console
        moved = 'hexabranchus-sanguineus-israel-red-sea-gulf-of-aqaba'
        # (2026-11-02) Goniobranchus geminus' "Djibouti · Gulf of Eilat" page: its trip moved to Bab el-Mandeb
        # (migration 0085 removed the stale area, see test_stale_species_areas)
        geminus = 'goniobranchus-geminus-djibouti-red-sea-gulf-of-aqaba'
        # (2026-11-21) identification issue #4: the Thailand observation of "Phyllidia multifaria" (a Red Sea endemic) is
        # Phyllidia elegans
        elegans = 'phyllidia-multifaria-thailand-indo-pacific-gulf-of-thailand'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[elegans][0], 'phyllidia-elegans-thailand-indo-pacific-gulf-of-thailand')
        # (2026-11-22) identification issue #38: the Romblon observation filed as the paper's Thuridilla sp. 4 is
        # Thuridilla gracilis (migration 0129 removed its card)
        gracilis = 'thuridilla-sp-4-2021-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[gracilis][0], 'thuridilla-gracilis-phillipines-indo-pacific-south-china-sea')
        # (2026-11-24) identification issue #9: the Anilao "Hypselodoris carnea" is H. skyleri (migration 0134)
        skyleri = 'hypselodoris-carnea-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[skyleri][0], 'hypselodoris-skyleri-phillipines-indo-pacific-south-china-sea')
        # (2026-12-08) migration 0141 gave the Romblon G. unidonta card back its address: 0137's redirect is withdrawn
        unidonta = 'goniodoridella-unidonta-phillipines-indo-pacific-south-china-sea'
        self.assertNotIn(unidonta, HISTORICAL_SPECIES_REDIRECTS)
        # (2026-11-29) the Romblon "Atagema sp. 12" is Jorunna cf. sp. 8 (migration 0139)
        jorunna = 'atagema-sp-12-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[jorunna][0], 'jorunna-sp-8-phillipines-indo-pacific-south-china-sea')
        # (2026-11-29) the Romblon "Atagema sp. 13" is Jorunna cf. sp. 9 (migration 0140)
        jorunna9 = 'atagema-sp-13-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[jorunna9][0], 'jorunna-sp-9-phillipines-indo-pacific-south-china-sea')
        # (2026-12-09) issue #44: the Romblon "Sakuraeolis sp. 1" juvenile is Sakuraeolis sp. juv. (migration 0144)
        sakuraeolis = 'sakuraeolis-sp-1-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[sakuraeolis][0], 'sakuraeolis-sp-phillipines-indo-pacific-south-china-sea')
        # (2026-12-09) migration 0147: 13 cards renamed in place take an address after their current name
        from importlib import import_module
        renamed = dict(import_module('observations.migrations.0147_species_addresses_by_current_name').RENAMES)
        for old, new in renamed.items():
            self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old][0], new)
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS['thecacera-sp-8-phillipines-indo-pacific'][0],
                         'thecacera-pikachu-phillipines-indo-pacific-south-china-sea')      # no chain
        # (2026-12-09) issue #13: the Pacific "Elysia grandifolia" cards are Elysia marginata (migration 0149)
        elysia = dict(import_module('observations.migrations.0149_elysia_grandifolia_pacific_marginata').RENAMES)
        for old, new in elysia.items():
            self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old][0], new)
        # (2026-12-09) issue #16: "Discodorid sp. A" (#218) was the photo of #6 Jorunna cf. sp. 8 (migration 0150)
        discodorid = 'discodorid-sp-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[discodorid][0], 'jorunna-sp-8-phillipines-indo-pacific-south-china-sea')
        # (2026-12-09) task #88: the Papua New Guinea "Coryphellina sp. 1" is Coryphellina flamma (migration 0152)
        flamma = 'coryphellina-sp-1-papua-new-guinea-png-pacific-ocen-bismarck-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[flamma][0], 'coryphellina-flamma-papua-new-guinea-png-pacific-ocen-bismarck-sea')
        from .test_philippines_old_addresses import OLD_SUFFIX, PHILIPPINES_OLD_ADDRESSES, RENAMED_SPECIES
        # (2026-12-14) the 84 old Philippines addresses from Search Console's 404 report
        philippines = {old + OLD_SUFFIX for old, _ in PHILIPPINES_OLD_ADDRESSES} | {old for old, _ in RENAMED_SPECIES}
        # (2026-12-24) five more old Philippines addresses from the next 404 report (test_gsc_404_dec2026)
        from .test_gsc_404_dec2026 import NEW_ENTRIES
        philippines |= set(NEW_ENTRIES)
        # (2026-12-28) migration 0163: the emptied Tenellia sp. 81 card leads to Phestilla sp. 91
        phestilla = 'tenellia-sp-81-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[phestilla][0], 'phestilla-sp-91-phillipines-indo-pacific-south-china-sea')
        philippines.add(phestilla)
        self.assertEqual(len(set(HISTORICAL_SPECIES_REDIRECTS) - philippines - set(renamed) - set(elysia) - {flamma, discodorid, MERGED, moved, geminus, elegans, gracilis, skyleri, jorunna, sakuraeolis,
                                                                  jorunna9}), 37)
        self.assertEqual(set(HISTORICAL_SPECIES_REDIRECTS) & {MERGED}, {MERGED})
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[moved][0], 'hexabranchus-sanguineus-sinai-red-sea-gulf-of-aqaba')
        self.assertEqual(len(HISTORICAL_SPECIES_REDIRECTS), 161)
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[OLD][0], CURRENT)
        for stem in UNRESOLVED:
            self.assertNotIn(stem + '-phillipines-indo-pacific', HISTORICAL_SPECIES_REDIRECTS)

    def test_invalid_slug_paths_and_external_targets_are_rejected(self):
        for slug in ('', 'https://example.com/species/', '//example.com', '../other',
                     'slug?lang=en', 'slug#fragment', 'slug/extra', 'slug\n', 'x' * 221):
            for field in ('old_slug', 'current_slug'):
                with self.subTest(slug=slug, field=field):
                    record = self.record()
                    record[field] = slug
                    with self.assertRaises(ValueError):
                        validate_mappings([record])

    def test_duplicate_sources_and_self_redirects_are_rejected(self):
        for records in ([self.record(), self.record()], [self.record('same', 'same')]):
            with self.assertRaises(ValueError):
                validate_mappings(records)

    def test_chains_and_cycles_are_rejected(self):
        for records in ([self.record('a', 'b'), self.record('b', 'c')],
                        [self.record('a', 'b'), self.record('b', 'a')]):
            with self.assertRaises(ValueError):
                validate_mappings(records)

    def test_malformed_records_and_unverified_sample_ids_are_rejected(self):
        for records in ({}, [None], [{}], [self.record(sample_id='invalid')],
                        [dict(self.record(), extra='unexpected')]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                validate_mappings(records)


class SpeciesRedirectTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('redirect-test-owner')
        self.country = Country.objects.create(name='פיליפינים', name_en='Phillipines')
        self.sea = Sea.objects.create(name='South China Sea', name_en='Indo Pacific - South China Sea')
        region = Region.objects.create(name='Romblon', name_en='Romblon', country=self.country, sea=self.sea)
        self.trip = DiveTrip.objects.create(title='Trip', year=2026, country=self.country, region=region)
        self.area, self.sample = self.make_destination(OLD, 0)

    def make_destination(self, old, index):
        current, sample_id = HISTORICAL_SPECIES_REDIRECTS[old]
        # Two historical sources can share one destination (the retired and the merged "sp. B" pages):
        # the second one's verified sample then belongs to the destination that already exists.
        existing = SpeciesArea.objects.filter(slug=current).first()
        species = existing.species if existing else Species.objects.create(scientific_name=f'Redirectfixture species{index}')
        # ... and two sources can verify the same observation (an address renamed twice, e.g. Sakuraeolis sp. 1)
        sample = Sample.objects.filter(transfer_id=sample_id).first()
        if sample is None:
            sample = Sample(owner=self.owner, trip=self.trip, species=species,
                            transfer_id=sample_id, video_url=f'https://youtu.be/{index:011d}')
            sample.save_reviewed()
        area = SpeciesArea.objects.get(species=sample.species)
        if area.slug != current:
            area.slug = current
            area.save(update_fields=['slug'])
        return area, sample

    def test_all_exact_mappings_redirect_once_to_live_current_pages(self):
        for index, (old, (current, _)) in enumerate(HISTORICAL_SPECIES_REDIRECTS.items(), 1):
            if old != OLD:
                self.make_destination(old, index)
            with self.subTest(old=old):
                self.assertRedirects(self.client.get(f'/species/{old}/'),
                                     f'/species/{current}/', status_code=301)
                page = self.client.get(f'/species/{current}/')
                self.assertEqual(page.status_code, 200)
                self.assertContains(page, f'<link rel="canonical" href="https://seaslugs.org.il/species/{current}/">')

    def test_unknown_and_four_unresolved_aliases_stay_404(self):
        for slug in [stem + '-phillipines-indo-pacific' for stem in UNRESOLVED] + [
                'unknown-phillipines-indo-pacific', OLD + '-2']:
            with self.subTest(slug=slug):
                self.assertEqual(self.client.get(f'/species/{slug}/').status_code, 404)

    def test_explicit_english_and_hebrew_parameters_survive_and_render(self):
        for lang in ('en', 'he'):
            with self.subTest(lang=lang):
                response = self.client.get(f'/species/{OLD}/?lang={lang}', follow=True)
                self.assertEqual(response.redirect_chain, [(f'/species/{CURRENT}/?lang={lang}', 301)])
                self.assertEqual(response.status_code, 200)
                canonical = f'https://seaslugs.org.il/species/{CURRENT}/' + ('?lang=en' if lang == 'en' else '')
                self.assertContains(response, f'<link rel="canonical" href="{canonical}">')

    def test_untrusted_query_parameters_cannot_select_a_destination(self):
        for query, suffix in [('lang=en&next=https://example.com/', '?lang=en'),
                              ('lang=invalid&next=//example.com/', ''), ('next=//example.com/', '')]:
            with self.subTest(query=query):
                response = self.client.get(f'/species/{OLD}/?{query}')
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response['Location'], f'/species/{CURRENT}/{suffix}')

    def test_missing_destination_does_not_redirect(self):
        self.area.delete()
        self.assertEqual(self.client.get(f'/species/{OLD}/').status_code, 404)

    def test_unpublished_deleted_and_media_less_destinations_do_not_redirect(self):
        for changes in ({'status': 'pending'}, {'deleted_at': timezone.now()},
                        {'image': '', 'video_url': ''},
                        {'image': '', 'video_url': 'not-a-valid-video'}):
            with self.subTest(changes=changes):
                original = {key: getattr(self.sample, key) for key in changes}
                Sample.objects.filter(pk=self.sample.pk).update(**changes)
                self.assertEqual(self.client.get(f'/species/{OLD}/').status_code, 404)
                Sample.objects.filter(pk=self.sample.pk).update(**original)

    def test_target_with_no_defining_sample_does_not_redirect(self):
        SpeciesArea.objects.filter(pk=self.area.pk).update(defining_sample=None)
        self.assertEqual(self.client.get(f'/species/{OLD}/').status_code, 404)

    def test_wrong_geography_variant_and_incomplete_observations_do_not_redirect(self):
        other_sea = Sea.objects.create(name='Western Pacific')
        for changes in ({'sea_id': other_sea.pk}, {'undetermined_variant': 'B'}):
            with self.subTest(changes=changes):
                original = {key: getattr(self.area, key) for key in changes}
                SpeciesArea.objects.filter(pk=self.area.pk).update(**changes)
                self.assertEqual(self.client.get(f'/species/{OLD}/').status_code, 404)
                SpeciesArea.objects.filter(pk=self.area.pk).update(**original)
        DiveTrip.objects.filter(pk=self.trip.pk).update(year=None)
        self.assertEqual(self.client.get(f'/species/{OLD}/').status_code, 404)

    def test_reused_slug_with_different_sample_uuid_does_not_redirect(self):
        Sample.objects.filter(pk=self.sample.pk).update(transfer_id=uuid4())
        self.assertEqual(self.client.get(f'/species/{CURRENT}/').status_code, 200)
        self.assertEqual(self.client.get(f'/species/{OLD}/').status_code, 404)

    def test_changing_defining_sample_keeps_verified_population_redirect(self):
        replacement = Sample(owner=self.owner, trip=self.trip, species=self.area.species,
                             video_url='https://youtu.be/11111111111')
        replacement.save_reviewed()
        SpeciesArea.objects.filter(pk=self.area.pk).update(defining_sample=replacement)
        self.assertRedirects(self.client.get(f'/species/{OLD}/'), f'/species/{CURRENT}/', status_code=301)

    def test_live_current_source_page_takes_precedence_over_alias(self):
        mapping = {CURRENT: HISTORICAL_SPECIES_REDIRECTS[OLD]}
        with patch('observations.species_redirects.HISTORICAL_SPECIES_REDIRECTS', mapping):
            self.assertEqual(self.client.get(f'/species/{CURRENT}/').status_code, 200)

    def test_stale_historical_area_can_redirect_without_changing_it(self):
        species = Species.objects.create(scientific_name='Stale historical')
        stale = SpeciesArea.objects.create(species=species, country=self.country, sea=self.sea, slug=OLD)
        self.assertRedirects(self.client.get(f'/species/{OLD}/'), f'/species/{CURRENT}/', status_code=301)
        stale.refresh_from_db()
        self.assertEqual(stale.slug, OLD)
        self.assertIsNone(stale.defining_sample_id)

    def test_other_population_with_same_species_name_remains_independent(self):
        country = Country.objects.create(name='Israel', name_en='Israel')
        sea = Sea.objects.create(name='Mediterranean', name_en='Mediterranean')
        region = Region.objects.create(name='Other locality', country=country, sea=sea)
        trip = DiveTrip.objects.create(title='Other trip', year=2026, country=country, region=region)
        Sample(owner=self.owner, trip=trip, species=self.area.species,
               video_url='https://youtu.be/11111111111').save_reviewed()
        other = SpeciesArea.objects.get(species=self.area.species, country=country, sea=sea)
        self.assertEqual(self.client.get(f'/species/{other.slug}/').status_code, 200)
        self.assertRedirects(self.client.get(f'/species/{OLD}/'), f'/species/{CURRENT}/', status_code=301)

    def test_sitemap_lists_current_destinations_and_excludes_all_historical_aliases(self):
        for index, old in enumerate(HISTORICAL_SPECIES_REDIRECTS, 1):
            if old != OLD:
                self.make_destination(old, index)
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response.status_code, 200)
        locations = {node.text for node in ElementTree.fromstring(response.content).iter(
            '{http://www.sitemaps.org/schemas/sitemap/0.9}loc')}
        for old, (current, _) in HISTORICAL_SPECIES_REDIRECTS.items():
            self.assertNotIn(f'https://seaslugs.org.il/species/{old}/', locations)
            self.assertIn(f'https://seaslugs.org.il/species/{current}/', locations)

    def test_redirect_requests_do_not_write_database_records(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(f'/species/{OLD}/')
        self.assertEqual(response.status_code, 301)
        self.assertTrue(queries.captured_queries)
        self.assertTrue(all(query['sql'].lstrip().upper().startswith('SELECT ')
                            for query in queries.captured_queries))
        self.area.refresh_from_db()
        self.assertEqual(self.area.slug, CURRENT)
        self.assertEqual(SpeciesArea.objects.count(), 1)
