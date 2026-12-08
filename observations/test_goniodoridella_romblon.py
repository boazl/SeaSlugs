from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Country, DiveTrip, IdentificationIssue, Region, Sample, Sea, Species, SpeciesArea, IdentificationQualifier

migration = import_module('observations.migrations.0137_goniodoridella_romblon_reviews')


class GoniodoridellaRomblonTests(TestCase):
    """Migration 0137 (owner's decisions): #66 "Goniodoridella cf. savignyi" becomes Goniodoridella sp. (rhinophores
    entirely white) on a card of its own, without cf. and with a new note; #67 moves in place from G. unidonta to
    G. savignyi and takes over that card, the emptied unidonta card is deleted (its URL redirects) and the species stays
    in the catalogue; issue #10 records the update with the photo labels to fix; issue #11 (H. melanesica) is rejected.
    Runs once."""

    def setUp(self):
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='פיליפינים', name_en='Phillipines')
        sea = Sea.objects.create(name='ים סין הדרומי', name_en='Indo-Pacific - South China Sea')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=ph,
                                       region=Region.objects.create(name='Romblon', country=ph, sea=sea))
        kw = dict(genus='Goniodoridella', family='Goniodorididae', order='Nudibranchia')
        self.savignyi = Species.objects.create(scientific_name='Goniodoridella savignyi', species='savignyi', **kw)
        self.unidonta = Species.objects.create(scientific_name='Goniodoridella unidonta', species='unidonta', **kw)
        self.s66 = Sample(owner=owner, species=self.savignyi, trip=trip, video_url='https://youtu.be/30000000001',
                          identification_qualifier='cf.')
        self.s66.save_reviewed()
        self.s67 = Sample(owner=owner, species=self.unidonta, trip=trip, video_url='https://youtu.be/30000000002')
        self.s67.save_reviewed()
        Sample.objects.filter(pk=self.s66.pk).update(transfer_id=migration.SAMPLE_66, note_he=migration.OLD_NOTE_START + ' ...')
        Sample.objects.filter(pk=self.s67.pk).update(transfer_id=migration.SAMPLE_67)
        self.issue10 = IdentificationIssue.objects.create(kind='range', status='decided', species=self.savignyi,
                                                          decision='הוחלט (אפשרות ב)', transfer_id=migration.ISSUE_10)
        self.issue11 = IdentificationIssue.objects.create(kind='range', status='checking', species=self.savignyi,
                                                          transfer_id=migration.ISSUE_11)

    def test_decisions(self):
        self.assertEqual(sorted(SpeciesArea.objects.values_list('slug', flat=True)),
                         ['goniodoridella-savignyi-phillipines-indo-pacific-south-china-sea',
                          'goniodoridella-unidonta-phillipines-indo-pacific-south-china-sea'])
        migration.forwards(apps, None)
        migration.forwards(apps, None)
        s66, s67 = Sample.objects.get(pk=self.s66.pk), Sample.objects.get(pk=self.s67.pk)
        self.assertEqual((s66.species.scientific_name, s66.identification_qualifier), ('Goniodoridella sp.', ''))
        self.assertEqual(s66.note_he, migration.NOTE_HE)
        self.assertEqual((s67.species_id, s67.transfer_id.hex), (self.savignyi.pk, migration.SAMPLE_67.replace('-', '')))
        areas = {a.slug: a.defining_sample_id for a in SpeciesArea.objects.all()}
        self.assertEqual(areas, {'goniodoridella-savignyi-phillipines-indo-pacific-south-china-sea': s67.pk,
                                 'goniodoridella-sp-phillipines-indo-pacific-south-china-sea': s66.pk})
        self.assertTrue(Species.objects.filter(pk=self.unidonta.pk).exists())
        self.issue10.refresh_from_db(); self.issue11.refresh_from_db()
        self.assertEqual(self.issue10.decision.count('מיגרציה 0137'), 1)
        self.assertEqual((self.issue10.status, self.issue10.action_photo), ('decided', 'needed'))
        self.assertEqual(self.issue11.status, 'rejected')

    def test_unidonta_url_is_not_redirected_any_more(self):
        # migration 0141 moved the observation back to G. unidonta, under the card's own address
        from .species_redirects import HISTORICAL_SPECIES_REDIRECTS
        self.assertNotIn('goniodoridella-unidonta-phillipines-indo-pacific-south-china-sea', HISTORICAL_SPECIES_REDIRECTS)

    def test_aff_is_an_available_qualifier(self):
        # aff. ("close to") sits beside cf. in the qualifier table (seeded by migration 0043)
        self.assertEqual(sorted(IdentificationQualifier.objects.values_list('code', flat=True)), ['aff.', 'cf.'])


class TambjaAffKavaTests(TestCase):
    """Migration 0138 (owner's decisions): the Romblon Tambja kava observation (#224) becomes "Tambja aff. kava" with a
    note (a note the owner wrote is kept) and its issue (#12) is decided with the photo label to fix; the Phestilla minor
    issue (#14) is rejected with low priority. Runs once; the card shows "aff." between genus and epithet."""

    def test_aff_and_rejected(self):
        m = import_module('observations.migrations.0138_tambja_aff_kava_phestilla_rejected')
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='פיליפינים', name_en='Philippines')
        sea = Sea.objects.create(name='ים סין הדרומי', name_en='South China Sea')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=ph,
                                       region=Region.objects.create(name='Romblon', country=ph, sea=sea))
        kava = Species.objects.create(scientific_name='Tambja kava', genus='Tambja', species='kava')
        s = Sample(owner=owner, species=kava, trip=trip, video_url='https://youtu.be/30000000001')
        s.save_reviewed()
        Sample.objects.filter(pk=s.pk).update(transfer_id=m.SAMPLE_224, note_en='mine')
        i12 = IdentificationIssue.objects.create(kind='range', status='open', species=kava, transfer_id=m.ISSUE_12)
        i14 = IdentificationIssue.objects.create(kind='classification', status='open', priority=2, species=kava,
                                                 transfer_id=m.ISSUE_14)
        m.forwards(apps, None)
        m.forwards(apps, None)
        s.refresh_from_db(); i12.refresh_from_db(); i14.refresh_from_db()
        self.assertEqual((s.identification_qualifier, s.note_en), ('aff.', 'mine'))
        self.assertIn('aff.', s.note_he)
        self.assertEqual((i12.status, i12.action_observation, i12.action_photo), ('decided', 'done', 'needed'))
        self.assertEqual((i14.status, i14.priority), ('rejected', 3))
        self.assertEqual(SpeciesArea.objects.get(species=kava).display_name, 'Tambja aff. kava')


class JorunnaCfSp8Tests(TestCase):
    """Migration 0139 (owner's decision): the Romblon observation filed as Atagema sp. 12 becomes "Jorunna cf. sp. 8"
    (3rd edition), in place, with a note; the catalogue gets Jorunna sp. 8 with the 3rd edition as its source; the
    observation gets a new Jorunna sp. 8 card and the emptied Atagema sp. 12 card is deleted (its URL redirects); Atagema
    sp. 12 stays in the catalogue. Runs once."""

    def test_moves_to_jorunna(self):
        from .species_redirects import HISTORICAL_SPECIES_REDIRECTS
        m = import_module('observations.migrations.0139_jorunna_cf_sp8')
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='פיליפינים', name_en='Phillipines')
        sea = Sea.objects.create(name='ים סין הדרומי', name_en='Indo-Pacific - South China Sea')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=ph,
                                       region=Region.objects.create(name='Romblon', country=ph, sea=sea))
        Species.objects.create(scientific_name='Jorunna funebris', genus='Jorunna', species='funebris',
                               family='Discodorididae', superfamily='Doridoidea', order='Nudibranchia', phylogenetic_order='310')
        atagema = Species.objects.create(scientific_name='Atagema sp. 12', genus='Atagema', species='sp. 12')
        s = Sample(owner=owner, species=atagema, trip=trip, video_url='https://youtu.be/30000000001')
        s.save_reviewed()
        Sample.objects.filter(pk=s.pk).update(transfer_id=m.SAMPLE)
        old = 'atagema-sp-12-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(list(SpeciesArea.objects.values_list('slug', flat=True)), [old])
        m.forwards(apps, None)
        m.forwards(apps, None)
        s.refresh_from_db()
        self.assertEqual((s.species.scientific_name, s.identification_qualifier), ('Jorunna sp. 8', 'cf.'))
        self.assertEqual((s.species.family, s.species.name_source), ('Discodorididae', m.NSSI3))
        self.assertEqual(s.species.source_display, 'Gosliner, Valdés & Behrens, 2026')
        self.assertIn('Atagema sp. 12', s.note_he)
        new = 'jorunna-sp-8-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(list(SpeciesArea.objects.values_list('slug', 'defining_sample_id')), [(new, s.pk)])
        self.assertEqual(SpeciesArea.objects.get(slug=new).display_name, 'Jorunna cf. sp. 8')
        self.assertTrue(Species.objects.filter(pk=atagema.pk).exists())
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old][0], new)


class JorunnaCfSp9Tests(TestCase):
    """Migration 0140 (owner's decision): the Romblon observation filed as Atagema sp. 13 becomes "Jorunna cf. sp. 9"
    (3rd edition), in place, with a note; the catalogue gets Jorunna sp. 9 with the 3rd edition as its source; the
    observation gets a new Jorunna sp. 9 card and the emptied Atagema sp. 13 card is deleted (its URL redirects); Atagema
    sp. 12 stays in the catalogue. Runs once."""

    def test_moves_to_jorunna_sp9(self):
        from .species_redirects import HISTORICAL_SPECIES_REDIRECTS
        m = import_module('observations.migrations.0140_jorunna_cf_sp9')
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='פיליפינים', name_en='Phillipines')
        sea = Sea.objects.create(name='ים סין הדרומי', name_en='Indo-Pacific - South China Sea')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=ph,
                                       region=Region.objects.create(name='Romblon', country=ph, sea=sea))
        Species.objects.create(scientific_name='Jorunna funebris', genus='Jorunna', species='funebris',
                               family='Discodorididae', superfamily='Doridoidea', order='Nudibranchia', phylogenetic_order='310')
        atagema = Species.objects.create(scientific_name='Atagema sp. 13', genus='Atagema', species='sp. 13')
        s = Sample(owner=owner, species=atagema, trip=trip, video_url='https://youtu.be/30000000001')
        s.save_reviewed()
        Sample.objects.filter(pk=s.pk).update(transfer_id=m.SAMPLE)
        old = 'atagema-sp-13-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(list(SpeciesArea.objects.values_list('slug', flat=True)), [old])
        m.forwards(apps, None)
        m.forwards(apps, None)
        s.refresh_from_db()
        self.assertEqual((s.species.scientific_name, s.identification_qualifier), ('Jorunna sp. 9', 'cf.'))
        self.assertEqual((s.species.family, s.species.name_source), ('Discodorididae', m.NSSI3))
        self.assertEqual(s.species.source_display, 'Gosliner, Valdés & Behrens, 2026')
        self.assertIn('Atagema sp. 13', s.note_he)
        new = 'jorunna-sp-9-phillipines-indo-pacific-south-china-sea'
        self.assertEqual(list(SpeciesArea.objects.values_list('slug', 'defining_sample_id')), [(new, s.pk)])
        self.assertEqual(SpeciesArea.objects.get(slug=new).display_name, 'Jorunna cf. sp. 9')
        self.assertTrue(Species.objects.filter(pk=atagema.pk).exists())
        self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old][0], new)


class GoniodoridellaRomblonPhotosTests(TestCase):
    """Migration 0141 (owner's decision from the re-captioned photos), after 0137: #67 is G. unidonta again, in place,
    with its card back under the original address; #66 is G. savignyi and takes that card (0137's note goes); #65 is
    "G. cf. geminae" with a note; the Goniodoridella sp. card stays for the Anilao observation; issue #10 is fixed with
    the update recorded once. Runs once."""

    def test_photos_decision(self):
        m137 = import_module('observations.migrations.0137_goniodoridella_romblon_reviews')
        m = import_module('observations.migrations.0141_goniodoridella_romblon_photos')
        owner = User.objects.create_user('owner', password='x')
        ph = Country.objects.create(name='פיליפינים', name_en='Phillipines')
        sea = Sea.objects.create(name='ים סין הדרומי', name_en='Indo-Pacific - South China Sea')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=ph,
                                       region=Region.objects.create(name='Romblon', country=ph, sea=sea))
        kw = dict(genus='Goniodoridella', family='Goniodorididae', order='Nudibranchia')
        sp = {n: Species.objects.create(scientific_name=f'Goniodoridella {n}', species=n, **kw)
              for n in ('savignyi', 'unidonta', 'geminae')}
        samples = {}
        for key, name, q in ((65, 'geminae', ''), (66, 'savignyi', 'cf.'), (67, 'unidonta', '')):
            s = Sample(owner=owner, species=sp[name], trip=trip, video_url=f'https://youtu.be/3000000000{key - 60}',
                       identification_qualifier=q)
            s.save_reviewed(); samples[key] = s
        Sample.objects.filter(pk=samples[65].pk).update(transfer_id=m.SAMPLE_65)
        Sample.objects.filter(pk=samples[66].pk).update(transfer_id=m.SAMPLE_66, note_he=m137.OLD_NOTE_START + ' ...')
        Sample.objects.filter(pk=samples[67].pk).update(transfer_id=m.SAMPLE_67)
        issue = IdentificationIssue.objects.create(kind='range', status='decided', species=sp['savignyi'],
                                                   transfer_id=m.ISSUE_10)
        m137.forwards(apps, None)
        unidonta = 'goniodoridella-unidonta-phillipines-indo-pacific-south-china-sea'
        self.assertFalse(SpeciesArea.objects.filter(slug=unidonta).exists())
        m.forwards(apps, None)
        m.forwards(apps, None)
        s65, s66, s67 = (Sample.objects.get(pk=samples[k].pk) for k in (65, 66, 67))
        self.assertEqual((s67.species_id, s67.identification_qualifier), (sp['unidonta'].pk, ''))
        self.assertEqual((s66.species_id, s66.identification_qualifier, s66.note_he), (sp['savignyi'].pk, '', ''))
        self.assertEqual((s65.species_id, s65.identification_qualifier), (sp['geminae'].pk, 'cf.'))
        self.assertIn('cf.', s65.note_he)
        areas = dict(SpeciesArea.objects.values_list('slug', 'defining_sample_id'))
        self.assertEqual(areas[unidonta], s67.pk)
        self.assertEqual(areas['goniodoridella-savignyi-phillipines-indo-pacific-south-china-sea'], s66.pk)
        self.assertEqual(areas['goniodoridella-geminae-phillipines-indo-pacific-south-china-sea'], s65.pk)
        self.assertIn('goniodoridella-sp-phillipines-indo-pacific-south-china-sea', areas)
        self.assertEqual(SpeciesArea.objects.get(slug='goniodoridella-geminae-phillipines-indo-pacific-south-china-sea').display_name,
                         'Goniodoridella cf. geminae')
        issue.refresh_from_db()
        self.assertEqual((issue.status, issue.decision.count('מיגרציה 0141')), ('fixed', 1))
