from importlib import import_module

from django.apps import apps
from django.test import TestCase

from .models import IdentificationIssue, Species

migration = import_module('observations.migrations.0143_missing_families_46_47')


class MissingFamiliesTests(TestCase):
    """Migration 0143 (issues #46, #47): Coryphellina sp. 1 and Tenellia sp. 17 get their genus's WoRMS classification
    (Flabellinidae / Trinchesiidae, Fionoidea, Nudibranchia) in their empty fields only; the issues are fixed. Runs once."""

    def test_fills_empty_classification_and_fixes_the_issues(self):
        cory = Species.objects.create(scientific_name='Coryphellina sp. 1', genus='Coryphellina', species='sp. 1', phylogenetic_order='701')
        ten = Species.objects.create(scientific_name='Tenellia sp. 17', genus='Tenellia', species='sp. 17', order='Nudibranchia')
        issues = [IdentificationIssue.objects.create(kind='other', status='open', species=s, transfer_id=t)
                  for s, (_, _, t) in zip((cory, ten), migration.FIXES)]
        migration.forwards(apps, None); migration.forwards(apps, None)
        cory.refresh_from_db(); ten.refresh_from_db()
        self.assertEqual((cory.family, cory.superfamily, cory.order, cory.phylogenetic_order),
                         ('Flabellinidae', 'Fionoidea', 'Nudibranchia', '701'))
        self.assertEqual((ten.family, ten.superfamily, ten.order), ('Trinchesiidae', 'Fionoidea', 'Nudibranchia'))
        for issue in issues:
            issue.refresh_from_db()
            self.assertEqual((issue.status, issue.action_catalog), ('fixed', 'done'))
            self.assertIn('0143', issue.decision)
