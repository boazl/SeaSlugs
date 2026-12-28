"""Migration 0163 (owner's decision, 28/12/2026): the Romblon observation filed as Tenellia sp. 81 (2nd edition, p. 299;
3rd edition Tenellia sp. 91, pp. 344-345) is "Phestilla sp. 91" -- a new catalogue species with the 3rd edition as its
source and both editions' names and pages as its publication names; the observation moves in place (same row and
transfer id) to a new card, the emptied Tenellia sp. 81 card is deleted and its address redirects there (no chains);
Tenellia sp. 81 stays in the catalogue; issue #32 gets the decision; runs once. Its source line reads "Gosliner, Valdés &
Behrens, 2026, as Tenellia sp. 91": Species.source_display adds "as <name>" when the source publication names the
species differently, and nothing when the names are the same or not recorded (catalog.js sends the same text)."""
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from .models import (Article, Country, DiveTrip, IdentificationIssue, Region, Sample, Sea, Species, SpeciesArea,
                     SpeciesPublicationName)
from .species_redirects import HISTORICAL_SPECIES_REDIRECTS

migration = import_module('observations.migrations.0163_phestilla_sp_91')
NEW_CARD = 'phestilla-sp-91-phillipines-indo-pacific-south-china-sea'


class PhestillaSp91MigrationTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='פיליפינים', name_en='Philippines')
        scs = Sea.objects.create(name='ים סין הדרומי', name_en='South China Sea', url_code='scs')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=ph,
                                       region=Region.objects.create(name='Romblon', country=ph, sea=scs))
        self.book2 = Article.objects.create(slug=migration.BOOK2, short_ref='NSSI-2 Gosliner, Valdés & Behrens, 2018', title_he='2')
        self.book3 = Article.objects.create(slug=migration.BOOK3, short_ref=migration.NSSI3, title_he='3')
        self.old = Species.objects.create(scientific_name='Tenellia sp. 81', genus='Tenellia', species='sp. 81',
                                          name_source='NSSI-2 Gosliner, Valdés & Behrens, 2018', family='Trinchesiidae',
                                          identification_he='חום בהיר', identification_en='Pale brown')
        sample = Sample(owner=owner, species=self.old, trip=trip, video_url='https://youtu.be/30000000091')
        sample.save_reviewed()
        Sample.objects.filter(pk=sample.pk).update(transfer_id=migration.SAMPLE)
        self.sample = sample.pk
        self.area = SpeciesArea.objects.get(species=self.old)
        self.issue = IdentificationIssue.objects.create(kind='book_edition', status='fixed', decision='הוחלט (09/12/2026)',
                                                        transfer_id=migration.ISSUE_32)

    def test_decision(self):
        migration.forwards(apps, None)
        migration.forwards(apps, None)                       # runs once
        sp = Species.objects.get(scientific_name='Phestilla sp. 91')
        self.assertEqual((sp.genus, sp.species, sp.name_source, sp.family), ('Phestilla', 'sp. 91', migration.NSSI3, 'Trinchesiidae'))
        self.assertIn('Gardineroseris', sp.food_en)
        self.assertEqual(sp.identification_he, 'חום בהיר')
        self.assertEqual(set(sp.articles.all()), {self.book2, self.book3})
        self.assertEqual(dict(SpeciesPublicationName.objects.filter(species=sp).values_list('article__slug', 'name')),
                         {migration.BOOK2: 'Tenellia sp. 81', migration.BOOK3: 'Tenellia sp. 91'})
        moved = Sample.objects.get(pk=self.sample)
        self.assertEqual((moved.species_id, str(moved.transfer_id)), (sp.pk, migration.SAMPLE))
        self.assertFalse(SpeciesArea.objects.filter(pk=self.area.pk).exists())
        card = SpeciesArea.objects.get(species=sp)
        self.assertEqual(card.slug, migration.NEW_PREFIX + self.area.slug[len(migration.OLD_PREFIX):])
        self.assertTrue(Species.objects.filter(pk=self.old.pk).exists())
        issue = IdentificationIssue.objects.get(pk=self.issue.pk)
        self.assertEqual(issue.decision.count('0163'), 1)
        self.assertEqual(issue.corrected_name, 'Phestilla sp. 91')
        self.assertEqual(sp.author_text('he'), 'Source: Gosliner, Valdés & Behrens, 2026, as Tenellia sp. 91')

    def test_nothing_without_the_observation(self):
        Sample.objects.filter(pk=self.sample).delete()
        migration.forwards(apps, None)
        self.assertFalse(Species.objects.filter(scientific_name='Phestilla sp. 91').exists())


class RedirectTests(TestCase):
    def test_both_old_addresses_lead_straight_to_the_new_card(self):
        for old in ('tenellia-sp-81-phillipines-indo-pacific', 'tenellia-sp-81-phillipines-indo-pacific-south-china-sea'):
            self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old][0], NEW_CARD, old)
            self.assertEqual(str(HISTORICAL_SPECIES_REDIRECTS[old][1]), migration.SAMPLE)
        self.assertNotIn(NEW_CARD, HISTORICAL_SPECIES_REDIRECTS)


class SourceAsNameTests(TestCase):
    def setUp(self):
        self.book = Article.objects.create(slug='book3', short_ref='NSSI-3 Gosliner, Valdés & Behrens, 2026', title_he='3')

    def species(self, name, published_as=None):
        genus, epithet = name.split(' ', 1)
        sp = Species.objects.create(scientific_name=name, genus=genus, species=epithet, name_source=self.book.short_ref)
        if published_as:
            SpeciesPublicationName.objects.create(species=sp, article=self.book, name=published_as, pages='1')
        return sp

    def test_a_different_name_in_the_source_is_added(self):
        self.assertEqual(self.species('Phestilla sp. 91', 'Tenellia sp. 91').source_display,
                         'Gosliner, Valdés & Behrens, 2026, as Tenellia sp. 91')

    def test_the_same_name_or_none_adds_nothing(self):
        self.assertEqual(self.species('Aegires sp. 13', 'Aegires sp. 13').source_display, 'Gosliner, Valdés & Behrens, 2026')
        self.assertEqual(self.species('Aegires sp. 14').source_display, 'Gosliner, Valdés & Behrens, 2026')

    def test_a_name_from_another_publication_is_not_used(self):
        other = Article.objects.create(slug='book2', short_ref='NSSI-2 Gosliner, Valdés & Behrens, 2018', title_he='2')
        sp = self.species('Aegires sp. 15')
        SpeciesPublicationName.objects.create(species=sp, article=other, name='Aegires sp. 8', pages='68')
        self.assertEqual(sp.source_display, 'Gosliner, Valdés & Behrens, 2026')
