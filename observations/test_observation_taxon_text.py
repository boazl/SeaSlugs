from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Sample, Species

m = import_module('observations.migrations.0148_observation_taxon_text_follows_species')


class ObservationTaxonTextTests(TestCase):
    """Migration 0148: a live observation's order / family / genus text follows its species (where the species has a
    value), so the edit form no longer shows -- and saves -- the genus from before a species change in place; a gallery
    title naming another genus or another number is cleared, a title without the variant letter stays."""

    def make(self, title, genus, species):
        owner = User.objects.get_or_create(username='owner')[0]
        return Sample.objects.create(owner=owner, kind='species', species=species, title=title, genus=genus,
                                     family='Discodorididae', order='Nudibranchia',
                                     video_url='https://youtu.be/%011d' % Sample.objects.count())

    def test_follows_species(self):
        jorunna = Species.objects.create(scientific_name='Jorunna sp. 9', genus='Jorunna', species='sp. 9',
                                         family='Discodorididae', order='Nudibranchia')
        aegires = Species.objects.create(scientific_name='Aegires sp. 12', genus='Aegires', species='sp. 12')
        cratena = Species.objects.create(scientific_name='Cratena sp. A', genus='Cratena', species='sp. A')
        a = self.make('Atagema sp 13', 'Atagema', jorunna)
        b = self.make('Aegires sp  7', 'Aegires', aegires)
        c = self.make('Cratena sp', 'Cratena', cratena)
        Sample.objects.filter(pk__in=[a.pk, b.pk]).update(genus='Atagema', family='Discodorididae')
        m.forwards(apps, None); m.forwards(apps, None)
        for row in (a, b, c): row.refresh_from_db()
        self.assertEqual((a.genus, a.title), ('Jorunna', ''))
        self.assertEqual((b.genus, b.title), ('Aegires', ''))
        self.assertEqual((c.genus, c.title), ('Cratena', 'Cratena sp'))
        self.assertEqual(b.family, 'Discodorididae')  # the species has no family: the observation keeps its own
