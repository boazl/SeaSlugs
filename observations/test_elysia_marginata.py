import uuid
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Country, DiveTrip, IdentificationIssue, Region, Sample, Sea, Species, SpeciesArea

m = import_module('observations.migrations.0149_elysia_grandifolia_pacific_marginata')


class ElysiaMarginataTests(TestCase):
    """Migration 0149 (issue #13): the Pacific "Elysia grandifolia" observations are Elysia marginata (Pease, 1871) --
    #151 (Anilao) as is, #556 (Timor) with cf. and a note -- in place, same rows and transfer ids; their cards take
    the new species and an address after the new name (the old addresses redirect); Elysia grandifolia stays in the
    catalogue; the issue is fixed with its decision, the photo labels still to change. Runs once."""

    def test_decision(self):
        owner = User.objects.create_user('owner', password='x')
        kw = dict(genus='Elysia', family='Plakobranchidae', order='Sacoglossa')
        grandifolia = Species.objects.create(scientific_name='Elysia grandifolia', species='grandifolia', **kw)
        marginata = Species.objects.create(scientific_name='Elysia marginata', species='marginata', **kw)
        rows = []
        for (tid, qualifier), (old, new) in zip(m.SAMPLES.items(), m.RENAMES):
            country = Country.objects.create(name=old); sea = Sea.objects.create(name=old)
            trip = DiveTrip.objects.create(code=old[-6:], title='t', year=2026, month=1, country=country,
                                           region=Region.objects.create(name=old, country=country, sea=sea))
            sample = Sample.objects.create(owner=owner, kind='species', species=grandifolia, trip=trip,
                                           transfer_id=uuid.UUID(tid), status='published',
                                           video_url='https://youtu.be/%011d' % len(rows))
            area = SpeciesArea.objects.create(species=grandifolia, country=country, sea=sea, slug=old,
                                              defining_sample=sample)
            rows.append((sample, area, qualifier, new))
        issue = IdentificationIssue.objects.create(kind='range', status='open', species=grandifolia,
                                                   transfer_id=uuid.UUID(m.ISSUE_13))
        m.forwards(apps, None); m.forwards(apps, None)
        for sample, area, qualifier, new in rows:
            sample.refresh_from_db(); area.refresh_from_db()
            self.assertEqual((sample.species_id, sample.identification_qualifier), (marginata.pk, qualifier))
            self.assertEqual((area.species_id, area.slug), (marginata.pk, new))
        self.assertIn('cf.', rows[1][0].note_he)
        self.assertEqual(rows[0][0].note_he, '')
        self.assertTrue(Species.objects.filter(pk=grandifolia.pk).exists())
        issue.refresh_from_db()
        self.assertEqual((issue.status, issue.corrected_species_id, issue.action_photo), ('fixed', marginata.pk, 'needed'))
        self.assertEqual(issue.decision.count('0149'), 1)
