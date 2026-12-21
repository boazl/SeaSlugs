import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from .models import (Article, Country, DiveTrip, Region, Sample, Sea, Species, SpeciesArea, SpeciesChange,
                     SpeciesPublicationName, SpeciesRedirect, TaxonFamily, TaxonGenus, TaxonOrder)
from .species_redirects import redirect_target


def jpeg(color):
    out = io.BytesIO(); Image.new('RGB', (120, 80), color).save(out, 'JPEG'); return out.getvalue()


class SpeciesChangeBase(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        override = override_settings(MEDIA_ROOT=self.temp.name, DATA_DIR=self.temp.name)
        override.enable(); self.addCleanup(override.disable)
        backup = patch('observations.table_transfer.create_backup', return_value=Path('test.sqlite3'))
        backup.start(); self.addCleanup(backup.stop)
        self.user = User.objects.create_superuser('boaz', password='x')
        country = Country.objects.create(name='Fiji'); sea = Sea.objects.create(name='Koro Sea')
        self.trip = DiveTrip.objects.create(code='R', title='Fiji 2023', year=2023, country=country,
                                            region=Region.objects.create(name='Taveuni', country=country, sea=sea))
        order = TaxonOrder.objects.create(name='Cephalaspidea', rank='order')
        family = TaxonFamily.objects.create(name='Gastropteridae', order=order, superfamily='Philinoidea')
        TaxonGenus.objects.create(name='Sagaminopteron', family=family)
        kw = dict(genus='Sagaminopteron', family='Gastropteridae', order='Cephalaspidea', superfamily='Philinoidea')
        self.nigro = Species.objects.create(scientific_name='Sagaminopteron nigropunctatum', species='nigropunctatum',
                                            author='Carlson & Hoff, 1973', **kw)
        self.psy = Species.objects.create(scientific_name='Sagaminopteron psychedelicum', species='psychedelicum',
                                          author='Carlson & Hoff, 1974', **kw)
        self.sample = self.observe(self.nigro, 'yellow', 'r-sagaminopteron-nigropunctatum.jpg')
        self.old_slug = SpeciesArea.objects.get(species=self.nigro).slug

    def observe(self, species, color, name, trip=None):
        sample = Sample(owner=self.user, species=species, trip=trip or self.trip)
        sample.image.save(name, ContentFile(jpeg(color)), save=False)
        sample.save_reviewed()
        return sample


class SpeciesRedirectTests(SpeciesChangeBase):
    """A species change in place that leaves a card with no observation records that card's address as leading for
    good (301) to the new card (SpeciesRedirect): from the edit form / tool (Sample.save_reviewed) and from the
    samples table transfer in the other environment; earlier addresses pointed straight at the newest card (no
    chains); a card that comes back to life loses its redirect; a card that still shows other observations gets
    none."""

    def change(self, species):
        self.sample.species = species; self.sample.save_reviewed()
        return SpeciesArea.objects.get(species=species).slug

    def test_emptied_card_redirects_to_the_new_one(self):
        new = self.change(self.psy)
        self.assertEqual(SpeciesRedirect.objects.get(old_slug=self.old_slug).current_slug, new)
        self.assertRedirects(self.client.get(f'/species/{self.old_slug}/'), f'/species/{new}/', status_code=301)
        self.assertRedirects(self.client.get(f'/species/{self.old_slug}/?lang=en'), f'/species/{new}/?lang=en',
                             status_code=301, fetch_redirect_response=False)

    def test_card_with_other_observations_keeps_its_address(self):
        other_trip = DiveTrip.objects.create(code='R2', title='Fiji 2024', year=2024, country=self.trip.country,
                                             region=self.trip.region)
        self.observe(self.nigro, 'blue', 'r2-sagaminopteron-nigropunctatum.jpg', other_trip)
        self.change(self.psy)
        self.assertFalse(SpeciesRedirect.objects.exists())
        self.assertEqual(self.client.get(f'/species/{self.old_slug}/').status_code, 200)

    def test_no_chains_and_a_revived_card_loses_its_redirect(self):
        third = Species.objects.create(scientific_name='Sagaminopteron ornatum', genus='Sagaminopteron', species='ornatum',
                                       author='Tokioka & Baba, 1964', family='Gastropteridae', order='Cephalaspidea')
        middle = self.change(self.psy)
        last = self.change(third)
        self.assertEqual(SpeciesRedirect.objects.get(old_slug=self.old_slug).current_slug, last)
        self.assertEqual(SpeciesRedirect.objects.get(old_slug=middle).current_slug, last)
        self.change(self.nigro)            # back again: its own address is live, and the others lead to it
        self.assertFalse(SpeciesRedirect.objects.filter(old_slug=self.old_slug).exists())
        self.assertEqual(redirect_target(middle), self.old_slug)
        self.assertEqual(self.client.get(f'/species/{self.old_slug}/').status_code, 200)

    def test_samples_table_transfer_records_the_same_redirect(self):
        from .table_transfer import apply, export_table, fingerprint
        Sample.objects.filter(pk=self.sample.pk).update(species=self.psy)      # the source: changed there
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        Sample.objects.filter(pk=self.sample.pk).update(species=self.nigro)    # the target: not yet
        apply(doc, fingerprint())
        new = SpeciesArea.objects.get(species=self.psy).slug
        self.assertEqual(SpeciesRedirect.objects.get(old_slug=self.old_slug).current_slug, new)
        self.assertEqual(SpeciesArea.objects.get(species=self.nigro).defining_sample_id, None)
        self.assertRedirects(self.client.get(f'/species/{self.old_slug}/'), f'/species/{new}/', status_code=301)


class SpeciesChangeToolTests(SpeciesChangeBase):
    """/admin/species-change/ (superusers): changes an observation's species in place -- an existing catalogue name, or
    a new one added on the spot (genus known; an "sp. N" with the source of its number and its pages there) -- with
    a new photo, or the current one kept under the new species' file name; logs the change with the steps for the
    other environment; refuses a species the trip already has (the edit form resolves that)."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.book = Article.objects.create(slug='nssi-3', title_en='NSSI 3',
                                           short_ref='NSSI-3 Gosliner, Valdés & Behrens, 2026')

    def post(self, **data):
        data.setdefault('sample', self.sample.pk)
        return self.client.post('/admin/species-change/', data)

    def test_page(self):
        self.assertEqual(self.client.get('/admin/species-change/').status_code, 200)
        page = self.client.get(f'/admin/species-change/?sample={self.sample.pk}')
        self.assertContains(page, 'Sagaminopteron nigropunctatum')
        # the observation is found by species name and / or trip, never by its number
        found = self.client.get('/admin/species-change/?q=sagamino')
        self.assertContains(found, f'?sample={self.sample.pk}')
        self.assertContains(found, 'Fiji 2023')
        self.assertContains(self.client.get('/admin/species-change/?trip=R'), f'?sample={self.sample.pk}')
        self.assertNotContains(self.client.get('/admin/species-change/?q=elysia'), f'?sample={self.sample.pk}')
        self.assertContains(self.client.get('/admin/species-change/?q=sagamino&trip=R'), 'Taveuni')
        # the edit form links to the tool
        self.assertContains(self.client.get(f'/observations/{self.sample.pk}/edit/'), f'/admin/species-change/?sample={self.sample.pk}')
        self.client.logout()
        self.assertNotEqual(self.client.get('/admin/species-change/').status_code, 200)

    def test_new_numbered_species_with_source_and_kept_photo(self):
        old_file = self.sample.image.name
        response = self.post(new_name='Sagaminopteron sp. 3', name_source=self.book.short_ref, pages='432')
        self.assertEqual(response.status_code, 302)
        self.sample.refresh_from_db()
        sp3 = Species.objects.get(scientific_name='Sagaminopteron sp. 3')
        self.assertEqual((self.sample.species, self.sample.genus, sp3.family, sp3.name_source),
                         (sp3, 'Sagaminopteron', 'Gastropteridae', self.book.short_ref))
        self.assertTrue(SpeciesPublicationName.objects.filter(species=sp3, article=self.book, pages='432').exists())
        self.assertEqual(self.sample.image.name, 'observations/r-sagaminopteron-sp-3.jpg')
        self.assertFalse((Path(self.temp.name) / old_file).exists())
        new = SpeciesArea.objects.get(species=sp3).slug
        self.assertRedirects(self.client.get(f'/species/{self.old_slug}/'), f'/species/{new}/', status_code=301)
        log = SpeciesChange.objects.get()
        self.assertEqual((log.old_name, log.new_name, log.new_species, log.photo, log.old_slug, log.new_slug),
                         ('Sagaminopteron nigropunctatum', 'Sagaminopteron sp. 3', True, 'kept', self.old_slug, new))
        self.assertContains(self.client.get('/admin/species-change/'), 'שינוי הכיתוב בתמונה')

    def test_existing_species_with_a_new_photo_and_qualifier(self):
        upload = SimpleUploadedFile('label.jpg', jpeg('red'), content_type='image/jpeg')
        self.post(new_name='Sagaminopteron psychedelicum', qualifier='', image=upload)
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.species, self.psy)
        self.assertEqual(SpeciesChange.objects.get().photo, 'new')
        with self.sample.image.open('rb') as handle:
            self.assertEqual(Image.open(handle).getpixel((5, 5))[0] > 200, True)

    def test_refusals(self):
        other = self.observe(self.psy, 'green', 'r-sagaminopteron-psychedelicum.jpg')
        response = self.post(new_name='Sagaminopteron psychedelicum')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'#{other.pk}')
        self.assertContains(self.post(new_name='Sagaminopteron nigropunctatum'), 'זה כבר המין של התצפית')
        self.assertContains(self.post(new_name='Sagaminopteron bilealbum'), 'מחבר')   # a described species needs an author
        self.assertContains(self.post(new_name='Unknowngenus sp. 1'), 'הסוג לא מוכר')
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.species, self.nigro)
        self.assertFalse(SpeciesChange.objects.exists())


class EarlierFormChangesTests(TestCase):
    """Migration 0159: the two cards emptied by species changes made in the edit form before 0158 (Micromelo undatus,
    Tenellia sp. B) lead for good to the new cards -- only where the old card has no published observation and the
    new card exists."""

    def test_redirects(self):
        import uuid
        from importlib import import_module
        from django.apps import apps
        m = import_module('observations.migrations.0159_redirects_for_earlier_form_changes')
        country = Country.objects.create(name='P'); sea = Sea.objects.create(name='S')
        for index, (old, new, _) in enumerate(m.REDIRECTS):
            a = Species.objects.create(scientific_name=f'Old species{index}', genus='Old', species=f'species{index}')
            b = Species.objects.create(scientific_name=f'New species{index}', genus='New', species=f'species{index}')
            SpeciesArea.objects.create(species=a, country=country, sea=sea, slug=old)
            if index == 0: SpeciesArea.objects.create(species=b, country=country, sea=sea, slug=new)
        m.forwards(apps, None); m.forwards(apps, None)
        self.assertEqual(SpeciesRedirect.objects.get(old_slug=m.REDIRECTS[0][0]).current_slug, m.REDIRECTS[0][1])
        self.assertFalse(SpeciesRedirect.objects.filter(old_slug=m.REDIRECTS[1][0]).exists())   # no new card here
