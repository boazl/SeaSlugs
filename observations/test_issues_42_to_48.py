from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from .models import (Article, Country, DiveTrip, IdentificationIssue, Region, Sample, Sea, Species, SpeciesArea,
                     SpeciesPublicationName, TaxonGenus)

m = import_module('observations.migrations.0144_issues_42_to_48_and_goniodoridella_text')


class Issues42To48Tests(TestCase):
    """Migration 0144 (owner's decisions): #44 the Romblon juvenile filed as Sakuraeolis sp. 1 becomes "Sakuraeolis sp.
    juv." in place on a new card, the emptied card is deleted (its address redirects) and the species stays; #45 the
    3rd edition's name of Stiliger sp. 1 (p. 464) is recorded; #48 Phyllidiella sp. A / B get the family Phyllidiidae;
    #42, #44, #45, #48 are fixed, #43 rejected, the task #88 notes the checked species; the Goniodoridella description
    follows the key (10 species, the savignyi complex; genus authority without parentheses) only while it holds the
    old text. Runs once."""

    def test_decisions(self):
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='פיליפינים', name_en='Phillipines')
        sea = Sea.objects.create(name='ים סין הדרומי', name_en='Indo-Pacific - South China Sea')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=ph,
                                       region=Region.objects.create(name='Romblon', country=ph, sea=sea))
        kw = dict(genus='Sakuraeolis', family='Facelinidae', order='Nudibranchia')
        sp1 = Species.objects.create(scientific_name='Sakuraeolis sp. 1', species='sp. 1', **kw)
        spp = Species.objects.create(scientific_name='Sakuraeolis sp.', species='sp.', **kw)
        s = Sample(owner=owner, species=sp1, trip=trip, video_url='https://youtu.be/30000000001'); s.save_reviewed()
        Sample.objects.filter(pk=s.pk).update(transfer_id=m.SAMPLE_245)
        stiliger = Species.objects.create(scientific_name='Stiliger sp. 1', genus='Stiliger', species='sp. 1')
        book = Article.objects.create(slug=m.NSSI3, title_en='NSSI-3', kind='guide', citation='Gosliner et al. 2026')
        for n in ('A', 'B'):
            Species.objects.create(scientific_name=f'Phyllidiella sp. {n}', genus='Phyllidiella', species=f'sp. {n}',
                                   family='Phyllidioidea', superfamily='Phyllidioidea')
        issues = {n: IdentificationIssue.objects.create(kind='other', status='open', transfer_id=t) for n, t in m.ISSUES.items()}
        genus = TaxonGenus.objects.create(name='Goniodoridella', description_he=m.OLD_DESC_HE + ' ...',
                                          description_en=m.OLD_DESC_EN + ' ...', sources='https://en.wikipedia.org/wiki/Goniodoridella')
        m.forwards(apps, None); m.forwards(apps, None)
        s.refresh_from_db()
        self.assertEqual((s.species_id, s.life_stage), (spp.pk, 'juv.'))
        self.assertEqual(list(SpeciesArea.objects.values_list('slug', 'defining_sample_id')),
                         [('sakuraeolis-sp-phillipines-indo-pacific-south-china-sea', s.pk)])
        self.assertTrue(Species.objects.filter(pk=sp1.pk).exists())
        self.assertEqual(list(SpeciesPublicationName.objects.filter(species=stiliger).values_list('article__slug', 'name', 'pages')),
                         [(m.NSSI3, 'Stiliger sp. 1', '464')])
        self.assertEqual(set(Species.objects.filter(genus='Phyllidiella').values_list('family', flat=True)), {'Phyllidiidae'})
        for issue in issues.values(): issue.refresh_from_db()
        self.assertEqual({n: issues[n].status for n in (42, 43, 44, 45, 48)},
                         {42: 'fixed', 43: 'rejected', 44: 'fixed', 45: 'fixed', 48: 'fixed'})
        self.assertEqual(issues[88].decision.count('0144'), 1)
        genus.refresh_from_db()
        self.assertTrue(genus.description_he.startswith('Goniodoridella Pruvot-Fol, 1933'))
        self.assertIn('10 מינים', genus.description_he)
        self.assertIn('savignyi complex', genus.description_en)
        self.assertIn('533841', genus.sources); self.assertIn('wikipedia', genus.sources)

    def test_a_rewritten_description_is_kept(self):
        genus = TaxonGenus.objects.create(name='Goniodoridella', description_he='טקסט שלי', description_en='mine')
        m.forwards(apps, None)
        genus.refresh_from_db()
        self.assertEqual((genus.description_he, genus.description_en), ('טקסט שלי', 'mine'))


class BookEditionNumbersClosedTests(TestCase):
    """Migration 0145 (owner's decision): renumberings within a genus keep the 2nd-edition number -- the issues are
    fixed (decision recorded once, catalogue done), Phyllidia sp. 1 gets its 3rd-edition name (Phyllidia sp. 2,
    pp. 236-237), Samla sp. 4's issue is rejected; no species is renamed."""

    def test_closes_the_issues(self):
        m145 = import_module('observations.migrations.0145_book_edition_numbers_closed')
        book = Article.objects.create(slug=m145.NSSI3, title_en='NSSI-3', kind='guide', citation='Gosliner et al. 2026')
        phyllidia = Species.objects.create(scientific_name='Phyllidia sp. 1', genus='Phyllidia', species='sp. 1')
        issues = {n: IdentificationIssue.objects.create(kind='book_edition', status='open', transfer_id=t)
                  for n, t in {**m145.FIXED, **m145.REJECTED}.items()}
        m145.forwards(apps, None); m145.forwards(apps, None)
        for issue in issues.values(): issue.refresh_from_db()
        self.assertEqual({n for n, i in issues.items() if i.status == 'fixed'}, set(m145.FIXED))
        self.assertEqual(issues[41].status, 'rejected')
        self.assertEqual(issues[17].decision.count('0145'), 1)
        self.assertIn('טיראן', issues[30].decision)
        self.assertEqual(list(SpeciesPublicationName.objects.filter(species=phyllidia).values_list('name', 'pages')),
                         [('Phyllidia sp. 2', '236-237')])
        self.assertEqual(Species.objects.get(pk=phyllidia.pk).scientific_name, 'Phyllidia sp. 1')


class WormsNamesMergedTests(TestCase):
    """Migration 0146 (issues #50-#86): a catalogue row under a name WoRMS no longer accepts, with no observation, is
    deleted when the accepted name has a row -- its names in publications and article links move to the accepted
    row, its issue points at it and is fixed; a row with an observation is left alone; Samla rubropurpurata is renamed
    in place to Launsina rubropurpurata (Flabellinidae). Runs once."""

    def test_merge_rename_and_keep(self):
        m146 = import_module('observations.migrations.0146_worms_names_merged')
        number, tid, old_name, accepted_name = m146.MERGES[0]
        old = Species.objects.create(scientific_name=old_name, genus=old_name.split()[0], species=old_name.split()[1])
        accepted = Species.objects.create(scientific_name=accepted_name, genus=accepted_name.split()[0], species=accepted_name.split()[1])
        book = Article.objects.create(slug='book', title_en='Book', kind='guide', citation='x')
        SpeciesPublicationName.objects.create(species=old, article=book, name=old_name, pages='12')
        old.articles.add(book)
        issue = IdentificationIssue.objects.create(kind='worms_name', status='open', species=old, transfer_id=tid)
        # a second one, but with an observation: kept
        n2, tid2, old2, acc2 = m146.MERGES[1]
        kept = Species.objects.create(scientific_name=old2, genus=old2.split()[0], species=old2.split()[1])
        Species.objects.create(scientific_name=acc2, genus=acc2.split()[0], species=acc2.split()[1])
        owner = User.objects.create_user('o', password='x')
        ph = Country.objects.create(name='P'); sea = Sea.objects.create(name='S')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, country=ph, region=Region.objects.create(name='R', country=ph, sea=sea))
        Sample(owner=owner, species=kept, trip=trip, video_url='https://youtu.be/30000000001').save_reviewed()
        samla = Species.objects.create(scientific_name='Samla rubropurpurata', genus='Samla', species='rubropurpurata',
                                       family='Samlidae', author='(Gosliner & Willan, 1991)')
        rename_issue = IdentificationIssue.objects.create(kind='worms_name', status='open', species=samla, transfer_id=m146.RENAME[1])
        m146.forwards(apps, None); m146.forwards(apps, None)
        self.assertFalse(Species.objects.filter(pk=old.pk).exists())
        self.assertEqual(list(SpeciesPublicationName.objects.values_list('species__scientific_name', 'pages')), [(accepted_name, '12')])
        self.assertIn(book, accepted.articles.all())
        issue.refresh_from_db(); rename_issue.refresh_from_db()
        self.assertEqual((issue.status, issue.species_id, issue.corrected_species_id), ('fixed', accepted.pk, accepted.pk))
        self.assertTrue(Species.objects.filter(pk=kept.pk).exists())
        samla.refresh_from_db()
        self.assertEqual((samla.scientific_name, samla.genus, samla.family), ('Launsina rubropurpurata', 'Launsina', 'Flabellinidae'))
        self.assertEqual(rename_issue.status, 'fixed')


class AddressesByCurrentNameTests(TestCase):
    """Migration 0147: a card renamed in place whose address carries another name takes the address of its current
    name (only while it has the old one and the new one is free); the old address redirects (301)."""

    def test_renames_the_address(self):
        m147 = import_module('observations.migrations.0147_species_addresses_by_current_name')
        old, new = m147.RENAMES[0]
        ph = Country.objects.create(name='P'); sea = Sea.objects.create(name='S')
        sp = Species.objects.create(scientific_name='Aegires sp. 12', genus='Aegires', species='sp. 12')
        area = SpeciesArea.objects.create(species=sp, country=ph, sea=sea, slug=old)
        m147.forwards(apps, None); m147.forwards(apps, None)
        area.refresh_from_db()
        self.assertEqual(area.slug, new)
