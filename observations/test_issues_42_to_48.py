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
