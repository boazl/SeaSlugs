import uuid
from importlib import import_module

from django.apps import apps
from django.test import TestCase

from .models import IdentificationIssue, Species, TaxonFamily, TaxonGenus, TaxonOrder

m = import_module('observations.migrations.0153_third_edition_species_added')


class ThirdEditionSpeciesTests(TestCase):
    """Migration 0153 (task #87): the 3rd edition's species that WoRMS accepts and the catalogue lacked are added as
    catalogue rows with author, original genus and taxonomy; new families get taxonomy rows under their order (and
    superfamily rows), new genera genus rows; an existing species row is never changed; the task is fixed. Runs
    once."""

    def setUp(self):
        TaxonOrder.objects.create(name='Pteropoda', rank='order', taxonomic_order='13')
        TaxonOrder.objects.create(name='Acochlidiacea', rank='order', taxonomic_order='15')
        TaxonOrder.objects.create(name='Nudibranchia', sub_order='Cladobranchia', rank='suborder')
        nudi = TaxonOrder.objects.create(name='Nudibranchia', sub_order='Doridina', rank='suborder')
        TaxonFamily.objects.create(name='Polyceridae', order=nudi, superfamily='Polyceroidea')

    def test_added(self):
        kept = Species.objects.create(scientific_name='Thecacera sesama', genus='Thecacera', species='sesama',
                                      author='kept as it was')
        task = IdentificationIssue.objects.create(kind='other', status='open', transfer_id=uuid.UUID(m.TASK_87))
        m.forwards(apps, None); m.forwards(apps, None)
        clio = Species.objects.get(scientific_name='Clio pyramidata')
        self.assertEqual((clio.author, clio.order, clio.superfamily, clio.family), ('Linnaeus, 1767', 'Pteropoda',
                                                                                    'Cavolinioidea', 'Cliidae'))
        cav = Species.objects.get(scientific_name='Cavolinia tridentata')
        self.assertEqual((cav.author, cav.original_genus), ('(Forsskål, 1775)', 'Anomia'))
        self.assertIn('marinespecies.org', cav.sources)
        poly = Species.objects.get(scientific_name='Polycera enesithsaba')
        self.assertEqual((poly.order, poly.superfamily, poly.family), ('Nudibranchia', 'Polyceroidea', 'Polyceridae'))
        self.assertEqual(Species.objects.get(pk=kept.pk).author, 'kept as it was')
        self.assertEqual(Species.objects.filter(scientific_name='Clio pyramidata').count(), 1)
        self.assertEqual(TaxonFamily.objects.get(name='Hantazuidae').order.sub_order, 'Cladobranchia')
        self.assertEqual(TaxonFamily.objects.filter(name='Cavoliniidae').count(), 1)
        self.assertTrue(TaxonGenus.objects.filter(name='Strubellia', family__name='Strubelliidae').exists())
        self.assertEqual(TaxonOrder.objects.filter(name='Pteropoda', superfamily='Cavolinioidea').count(), 1)
        task.refresh_from_db()
        self.assertEqual((task.status, task.action_catalog), ('fixed', 'done'))
        self.assertEqual(task.decision.count('0153'), 1)
