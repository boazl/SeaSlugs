import uuid
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Country, DiveTrip, IdentificationIssue, Region, Sample, Sea, Species, SpeciesArea

m = import_module('observations.migrations.0150_issues_15_16_tenellia_discodorid')


class Issues15And16Tests(TestCase):
    """Migration 0150: #15 (Tenellia sp. by WoRMS) is rejected with no change; #16 is fixed -- the observation filed as
    "Discodorid sp. A" (#218, the very photo of #6 Jorunna cf. sp. 8) is soft-deleted and its card removed (its
    address redirects), Discodorid sp. A stays in the catalogue. Runs once."""

    def test_decisions(self):
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='P'); sea = Sea.objects.create(name='S')
        trip = DiveTrip.objects.create(code='H', title='h', year=2025, month=3, country=ph,
                                       region=Region.objects.create(name='Anilao', country=ph, sea=sea))
        sp = Species.objects.create(scientific_name='Discodorid sp. A', genus='Discodorid', species='sp. A')
        sample = Sample.objects.create(owner=owner, kind='species', species=sp, trip=trip, status='published',
                                       transfer_id=uuid.UUID(m.SAMPLE_218), video_url='https://youtu.be/30000000218')
        SpeciesArea.objects.create(species=sp, country=ph, sea=sea, slug=m.CARD, defining_sample=sample)
        i15 = IdentificationIssue.objects.create(kind='classification', status='open', transfer_id=uuid.UUID(m.ISSUE_15))
        i16 = IdentificationIssue.objects.create(kind='classification', status='open', transfer_id=uuid.UUID(m.ISSUE_16))
        m.forwards(apps, None); m.forwards(apps, None)
        sample.refresh_from_db(); i15.refresh_from_db(); i16.refresh_from_db()
        self.assertIsNotNone(sample.deleted_at)
        self.assertFalse(SpeciesArea.objects.filter(slug=m.CARD).exists())
        self.assertTrue(Species.objects.filter(pk=sp.pk).exists())
        self.assertEqual(i15.status, 'rejected')
        self.assertEqual((i16.status, i16.action_delete), ('fixed', 'done'))
        self.assertEqual(i16.decision.count('0150'), 1)
