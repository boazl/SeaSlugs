import unicodedata
import uuid
from importlib import import_module

from django.apps import apps
from django.test import TestCase

from .models import IdentificationIssue, Species

m = import_module('observations.migrations.0151_issue_49_numbered_species_sources')


class Issue49Tests(TestCase):
    """Migration 0151 (issue #49): numbered "sp." species show their source line, not an author -- Phyllidiella sp. 2
    loses the source typed into its author fields (only that text, in either Unicode form), its name source stays and is what the site
    shows; the issue is fixed. Runs once."""

    def test_decision(self):
        sp = Species.objects.create(scientific_name='Phyllidiella sp. 2', genus='Phyllidiella', species='sp. 2',
                                    author=unicodedata.normalize('NFD', m.STRAY), formatted_author=m.STRAY,
                                    name_source='NSSI-2 Gosliner, Valdés & Behrens, 2018')
        other = Species.objects.create(scientific_name='Phyllidiella pustulosa', genus='Phyllidiella',
                                       species='pustulosa', author='(Cuvier, 1804)')
        issue = IdentificationIssue.objects.create(kind='other', status='open', transfer_id=uuid.UUID(m.ISSUE_49))
        m.forwards(apps, None); m.forwards(apps, None)
        sp.refresh_from_db(); other.refresh_from_db(); issue.refresh_from_db()
        self.assertEqual((sp.author, sp.formatted_author), ('', ''))
        self.assertEqual(sp.author_text(), 'Source: Gosliner, Valdés & Behrens, 2018')
        self.assertEqual(other.author, '(Cuvier, 1804)')
        self.assertEqual((issue.status, issue.action_catalog), ('fixed', 'done'))
        self.assertEqual(issue.decision.count('0151'), 1)
