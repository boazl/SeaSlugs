"""An English version of an observation's video (Sample.video_url_en).

Rule: an observation may have, besides its YouTube link, an optional link to an English version of the same video.
In the English view (?lang=en) every place that plays or links the observation's video uses the English version when
there is one -- the species page's main video, its "more observations" cards and lightbox links, a genus/family/order
page's hero, a dive-trip page's hero, and the gallery's player (catalog.js carries video_id_en; app.js videoOf picks
it in the English view). The Hebrew view always uses the regular link. The English version needs a regular link and
must differ from it. It travels with the samples table transfer; a row from a file exported before it existed keeps
the target's own value."""
import json
import re
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from .models import Country, DiveTrip, Region, Sample, Sea, Species, SpeciesArea, TaxonFamily, TaxonGenus, TaxonOrder

HE, EN, OTHER = 'https://youtu.be/hebrewvid01', 'https://youtu.be/englishvi01', 'https://youtu.be/secondvid01'


class EnglishVideoTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_superuser('owner', password='x')
        country = Country.objects.create(name='הפיליפינים', name_en='Philippines')
        sea = Sea.objects.create(name='ים סין הדרומי', name_en='South China Sea')
        region = Region.objects.create(name='אנילאו', name_en='Anilao', country=country, sea=sea)
        self.trip = DiveTrip.objects.create(title='Anilao', year=2025, country=country, region=region)
        self.trip2 = DiveTrip.objects.create(title='Anilao 2', year=2023, country=country, region=region)
        order = TaxonOrder.objects.create(name='Nudibranchia')
        family = TaxonFamily.objects.create(name='Facelinidae', order=order)
        self.genus = TaxonGenus.objects.create(name='Pteraeolidia', family=family)
        self.species = Species.objects.create(genus='Pteraeolidia', species='semperi', author='(Bergh, 1870)',
                                              family='Facelinidae', order='Nudibranchia')
        self.main = Sample(owner=self.owner, species=self.species, trip=self.trip, video_url=HE, video_url_en=EN)
        self.main.save_reviewed()
        self.other = Sample(owner=self.owner, species=self.species, trip=self.trip2, video_url=OTHER)
        self.other.save_reviewed()
        self.area = SpeciesArea.objects.get(species=self.species)
        SpeciesArea.objects.filter(pk=self.area.pk).update(defining_sample=self.main)

    def page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.content.decode()

    def test_the_model_picks_the_video_of_the_language(self):
        self.assertEqual(self.main.video_url_for('en'), EN)
        self.assertEqual(self.main.video_url_for('he'), HE)
        self.assertEqual(self.other.video_url_for('en'), OTHER)      # no English version: the regular link

    def test_the_english_version_needs_a_regular_link_that_differs(self):
        lone = Sample(owner=self.owner, species=self.species, trip=self.trip, video_url_en=EN, image='x.jpg')
        with self.assertRaises(ValidationError) as caught:
            lone.full_clean(validate_constraints=False)
        self.assertIn('video_url_en', caught.exception.message_dict)
        self.main.video_url_en = 'https://www.youtube.com/watch?v=hebrewvid01'
        with self.assertRaises(ValidationError) as caught:
            self.main.full_clean(validate_constraints=False)
        self.assertIn('video_url_en', caught.exception.message_dict)
        self.main.video_url_en = 'not a link'
        with self.assertRaises(ValidationError):
            self.main.full_clean(validate_constraints=False)

    def test_the_species_page_plays_the_english_version_in_english_only(self):
        url = f'/species/{self.area.slug}/'
        hebrew, english = self.page(url), self.page(url + '?lang=en')
        self.assertIn('embed/hebrewvid01', hebrew)
        self.assertNotIn('englishvi01', hebrew)
        self.assertIn('embed/englishvi01', english)
        self.assertNotIn('hebrewvid01', english)
        self.assertIn(OTHER, english)                   # an observation without an English version keeps its own
        # ?obs=2 with ?play in English: the other observation leads, its own (only) video
        self.assertIn('embed/secondvid01', self.page(url + '?lang=en&obs=2&play=1'))

    def test_the_main_card_links_the_english_version_when_another_observation_leads(self):
        english = self.page(f'/species/{self.area.slug}/?lang=en&obs=2')
        self.assertIn(EN, english)                      # the main observation's card in "more observations"
        self.assertNotIn(HE, english)

    def test_the_genus_page_hero_and_the_trip_page_use_the_english_version(self):
        TaxonGenus.objects.filter(pk=self.genus.pk).update(defining_sample=self.main)
        genus_url = '/genus/Pteraeolidia/'
        self.assertIn('embed/englishvi01', self.page(genus_url + '?lang=en'))
        self.assertIn('embed/hebrewvid01', self.page(genus_url + '?lang=he'))   # the chosen language sticks
        from .trip_page import taxon_media
        self.assertEqual(taxon_media(self.main, 'en')[2], 'englishvi01')
        self.assertEqual(taxon_media(self.main, 'he')[2], 'hebrewvid01')
        self.assertEqual(taxon_media(self.main)[2], 'hebrewvid01')

    def test_the_gallery_catalog_carries_the_english_video_and_app_js_picks_it(self):
        text = self.client.get('/catalog.js').content.decode()
        data = json.loads(text.split('=', 1)[1].strip().removesuffix(';'))
        samples = [s for s in re.findall(r'"video_id_en": ("[^"]*"|null)', json.dumps(data))]
        self.assertIn('"englishvi01"', samples)
        app = (Path(settings.BASE_DIR) / 'dist' / 'app.js').read_text(encoding='utf-8')
        self.assertIn("function videoOf(item) {\n    return (language === 'en' && item.video_id_en) || item.video_id;", app)
        self.assertIn('showMedia(videoOf(sample)', app)
        self.assertIn('showMedia(videoOf(c)', app)

    def test_the_observation_form_offers_the_field(self):
        self.client.force_login(self.owner)
        response = self.client.get(f'/observations/{self.main.pk}/edit/')
        self.assertContains(response, 'name="video_url_en"')

    def test_the_samples_transfer_carries_it_and_an_older_file_keeps_the_target_value(self):
        from .table_transfer import apply, export_table, fingerprint
        doc = export_table('samples')
        row = next(r for r in doc['rows'] if r['transfer_id'] == str(self.main.transfer_id))
        self.assertEqual(row['video_url_en'], EN)
        row['video_url_en'] = 'https://youtu.be/newenglish1'
        with patch('observations.table_transfer.create_backup', return_value=Path('b.sqlite3')):
            apply(doc, fingerprint())
        self.main.refresh_from_db()
        self.assertEqual(self.main.video_url_en, 'https://youtu.be/newenglish1')
        for r in doc['rows']:
            r.pop('video_url_en')                       # a file from before the field existed
        with patch('observations.table_transfer.create_backup', return_value=Path('b.sqlite3')):
            apply(doc, fingerprint())
        self.main.refresh_from_db()
        self.assertEqual(self.main.video_url_en, 'https://youtu.be/newenglish1')
