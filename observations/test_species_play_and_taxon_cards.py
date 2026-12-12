"""Species page ?play flag, the gallery's taxon cards and the sub-order / superfamily texts (2026-12-11).

Rules:
  * A species page opened with ?play (e.g. from a Facebook post) starts its main YouTube video by itself, muted
    (browsers allow autoplay only muted); without the flag the video waits for a click.
  * A video started that way gets a large sound button over it; a tap turns the sound on (phones often hide
    YouTube's own unmute control).
  * ?obs=N puts the page's N-th observation (1 = the main one, then "more observations" in order) in the main place
    (hero, share links); with ?play its video starts. A larger number is tried as an observation id; one that
    matches nothing is ignored. Each extra observation links to its own ?obs=N.
  * A species page with a video offers a second share link, the page address with ?play=1.
  * A gallery taxon card: the picture opens the taxon in the gallery, the name opens the taxon's page; there is no
    separate "לדף ↗" link.
  * Migration 0155 fills the description of sub-order and superfamily rows only where it is still blank.
"""
from importlib import import_module
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Country, DiveTrip, Region, Sample, Sea, Species, SpeciesArea, TaxonOrder


class SpeciesPlayFlagTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user('owner', password='x')
        country = Country.objects.create(name='Israel')
        sea = Sea.objects.create(name='Mediterranean')
        region = Region.objects.create(name='Akhziv', country=country, sea=sea)
        trip = DiveTrip.objects.create(title='t', year=2026, month=2, country=country, region=region)
        species = Species.objects.create(scientific_name='Test species', genus='Test', species='species')
        Sample(owner=owner, species=species, trip=trip, video_url='https://youtu.be/00000000001').save_reviewed()
        self.url = f'/species/{SpeciesArea.objects.get(species=species).slug}/'

    def test_without_the_flag_the_video_waits(self):
        page = self.client.get(self.url).content.decode()
        self.assertFalse('enablejsapi=1&amp;autoplay=1' in page)

    def test_play_starts_the_video_muted(self):
        for query in ('?play', '?play=1', '?Play=1', '?PLAY'):
            page = self.client.get(self.url + query).content.decode()
            self.assertIn('enablejsapi=1&amp;autoplay=1&amp;mute=1&amp;playsinline=1', page)

    def test_a_share_link_that_plays_the_video(self):
        page = self.client.get(self.url).content.decode()
        self.assertIn('id="species-share-play-link"', page)
        self.assertIn('?play=1</a>', page)


    def test_the_player_script_starts_a_muted_video(self):
        js = (Path(settings.BASE_DIR) / 'dist' / 'youtube-fallback.js').read_text(encoding='utf-8')
        self.assertIn('e.target.mute(); e.target.playVideo();', js)
        # a sound button over a video that started muted (phones often hide YouTube's own unmute control)
        self.assertIn('player.unMute(); player.setVolume(100);', js)


class ChosenObservationTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user('owner', password='x')
        country = Country.objects.create(name='Israel')
        sea = Sea.objects.create(name='Mediterranean')
        region = Region.objects.create(name='Akhziv', country=country, sea=sea)
        trip = DiveTrip.objects.create(title='t', year=2026, month=2, country=country, region=region)
        trip2 = DiveTrip.objects.create(title='t2', year=2026, month=3, country=country, region=region)
        species = Species.objects.create(scientific_name='Test species', genus='Test', species='species')
        self.first = Sample(owner=owner, species=species, trip=trip, video_url='https://youtu.be/00000000001')
        self.first.save_reviewed()
        self.second = Sample(owner=owner, species=species, trip=trip2, video_url='https://youtu.be/00000000002')
        self.second.save_reviewed()
        self.url = f'/species/{SpeciesArea.objects.get(species=species).slug}/'

    def hero(self, page):
        return page.split('class="species-hero"')[1].split('</article>')[0]

    def test_obs_2_is_the_second_observation_of_the_page(self):
        for query in ('?play=1&obs=2', '?obs=2&play=1', '?OBS=2&Play=1'):
            page = self.client.get(self.url + query).content.decode()
            self.assertIn('embed/00000000002?enablejsapi=1&amp;autoplay=1', self.hero(page))
            self.assertIn('?obs=2&amp;play=1</a>', page)
            self.assertIn('?obs=2</a>', page)
            self.assertIn('youtu.be/00000000001', page.split('class="species-hero"')[1].split('</article>', 1)[1])   # 1st moves down

    def test_a_larger_number_is_an_observation_id(self):
        page = self.client.get(f'{self.url}?obs={self.second.pk + 1000}').content.decode()
        self.assertIn('embed/00000000001', self.hero(page))
        if self.second.pk > 2:
            page = self.client.get(f'{self.url}?obs={self.second.pk}').content.decode()
            self.assertIn('embed/00000000002', self.hero(page))

    def test_without_obs_the_defining_observation_leads(self):
        page = self.client.get(self.url).content.decode()
        self.assertIn('embed/00000000001', self.hero(page))
        self.assertIn('href="?obs=2#obs-', page)     # the extra observation links to its own ?obs=2

    def test_an_unknown_obs_is_ignored(self):
        page = self.client.get(f'{self.url}?obs=999999').content.decode()
        self.assertIn('embed/00000000001', self.hero(page))


class GalleryTaxonCardTests(TestCase):
    def test_the_name_opens_the_page_and_there_is_no_page_link(self):
        app = (Path(settings.BASE_DIR) / 'dist' / 'app.js').read_text(encoding='utf-8')
        self.assertIn("name.className = 'taxon-card-name'", app)
        self.assertNotIn('לדף ↗', app)
        self.assertNotIn("'taxon-card-page'", app)


class SuperfamilyTextsMigrationTests(TestCase):
    def test_fills_only_blank_descriptions(self):
        filled = TaxonOrder.objects.create(name='Nudibranchia', sub_order='Cladobranchia', superfamily='Fionoidea')
        kept = TaxonOrder.objects.create(name='Sacoglossa', superfamily='Oxynooidea', description_he='קיים')
        import_module('observations.migrations.0155_superfamily_suborder_texts').run(apps, None)
        filled.refresh_from_db(); kept.refresh_from_db()
        self.assertIn('hydroids', filled.description_en)
        self.assertEqual(kept.description_he, 'קיים')
        self.assertIn('Caulerpa', kept.description_en)
