import uuid
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Country, DiveTrip, IdentificationIssue, Region, Sample, Sea, Species, SpeciesArea

m = import_module('observations.migrations.0152_coryphellina_flamma_task_88_closed')


class CoryphellinaFlammaTests(TestCase):
    """Migration 0152 (task #88): the Papua New Guinea "Coryphellina sp. 1" (#513) is Coryphellina flamma, in place
    (same row and transfer id); its card takes the species and the address after the new name (the old one
    redirects); Coryphellina sp. 1 stays in the catalogue; the task is closed with its decision, the photo label still
    to change. Runs once."""

    def test_decision(self):
        owner = User.objects.create_user('owner', password='x')
        png = Country.objects.create(name='PNG'); sea = Sea.objects.create(name='Bismarck')
        trip = DiveTrip.objects.create(code='Z2', title='z2', year=1998, month=1, country=png,
                                       region=Region.objects.create(name='Madang', country=png, sea=sea))
        kw = dict(genus='Coryphellina', family='Flabellinidae', order='Nudibranchia')
        sp1 = Species.objects.create(scientific_name='Coryphellina sp. 1', species='sp. 1', **kw)
        flamma = Species.objects.create(scientific_name='Coryphellina flamma', species='flamma', **kw)
        sample = Sample.objects.create(owner=owner, kind='species', species=sp1, trip=trip, status='published',
                                       transfer_id=uuid.UUID(m.SAMPLE_513), video_url='https://youtu.be/30000000513')
        area = SpeciesArea.objects.create(species=sp1, country=png, sea=sea, slug=m.OLD, defining_sample=sample)
        task = IdentificationIssue.objects.create(kind='other', status='open', transfer_id=uuid.UUID(m.TASK_88))
        m.forwards(apps, None); m.forwards(apps, None)
        sample.refresh_from_db(); area.refresh_from_db(); task.refresh_from_db()
        self.assertEqual(sample.species_id, flamma.pk)
        self.assertEqual((area.species_id, area.slug), (flamma.pk, m.NEW))
        self.assertTrue(Species.objects.filter(pk=sp1.pk).exists())
        self.assertEqual((task.status, task.action_photo), ('fixed', 'needed'))
        self.assertEqual(task.decision.count('0152'), 1)
