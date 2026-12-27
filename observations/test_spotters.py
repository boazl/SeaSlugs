"""Spotters: the person who finds the animals is credited beside the photographer (observations/spotters.py)."""
import json
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import TestCase

from .models import Country, DiveTrip, Profile, Region, Sample, Sea, Species
from .spotters import SPOTTER_GROUP, spotter_gallery_url, spotter_users
from .table_transfer import apply, export_table, fingerprint, plan


class SpotterCase(TestCase):
    def setUp(self):
        self.manager = User.objects.create_superuser('boss', 'b@example.com', 'a-valid-password-927', first_name='בעז', last_name='ליבס')
        self.group = Group.objects.get(name=SPOTTER_GROUP)        # migration 0162
        self.kier = self.spotter('kier.odnim', 'קייר', 'אודנים', 'Kier', 'Odnim')
        self.herbert = self.spotter('herbert', 'הרברט', '', 'Herbert', '')
        self.country = Country.objects.create(name='פיליפינים', name_en='Philippines')
        self.region = Region.objects.create(name='רומבלון', name_en='Romblon', country=self.country, sea=Sea.objects.create(name='ים'))
        self.trip = DiveTrip.objects.create(title='Romblon', code='V', year=2026, month=2, country=self.country, region=self.region)
        self.species = Species.objects.create(scientific_name='Phyllidia ocellata', genus='Phyllidia', species='ocellata', author='Cuvier, 1804')
        self.sample = Sample(owner=self.manager, trip=self.trip, species=self.species, video_url='https://youtu.be/aaaaaaaaaaa')
        self.sample.save_reviewed()

    def spotter(self, username, first, last, first_en, last_en):
        user = User.objects.create_user(username, first_name=first, last_name=last, is_active=False)
        user.groups.add(self.group)
        Profile.objects.create(user=user, first_name_en=first_en, last_name_en=last_en, phone='+63 900 000 0000')
        return user

    def set_trip_spotter(self, user):
        self.trip.spotter = user
        self.trip.save()

    def fresh(self):
        return Sample.objects.get(pk=self.sample.pk)

    def catalog(self):
        return json.loads(self.client.get('/catalog.js').content.decode().split('=', 1)[1].strip().removesuffix(';'))

    def collection(self):
        Sample(kind='collection', owner=self.manager, trip=self.trip, title='Romblon 2026',
               video_url='https://youtu.be/ccccccccccc').save_reviewed(approve=True)


class CreditedSpotterTests(SpotterCase):
    """An observation's spotter is its own, else its trip's; with neither, no spotter is mentioned anywhere. The name
    follows the page's language, appears in every card and caption beside the photographer (also on a signed-in
    photographer's own pictures, which hide his own name), and links to the spotter's gallery on the main captions."""

    def test_own_then_trip_then_none(self):
        self.assertIsNone(self.fresh().credited_spotter)
        self.set_trip_spotter(self.kier)
        self.assertEqual(self.fresh().credited_spotter, self.kier)
        self.sample.spotter = self.herbert
        self.sample.save()
        self.assertEqual(self.fresh().credited_spotter, self.herbert)

    def test_an_observation_without_a_trip(self):
        self.assertIsNone(Sample(kind='genus', genus='Phyllidia', owner=self.manager).credited_spotter)

    def test_no_spotter_no_mention(self):
        self.collection()
        slug = self.species.areas.get().slug
        for url in (f'/species/{slug}/', '/trip/V/', '/observations/trips/'):
            self.assertNotContains(self.client.get(url), 'ספוטר:')
        catalog = self.catalog()
        self.assertEqual(catalog['spotters'], {})
        self.assertIsNone(catalog['species'][0]['samples'][0]['spotter'])

    def test_pages_name_the_spotter_in_their_language(self):
        self.set_trip_spotter(self.kier)
        self.collection()
        slug = self.species.areas.get().slug
        for url in (f'/species/{slug}/', '/trip/V/'):
            page = self.client.get(url + '?lang=he')
            self.assertContains(page, 'ספוטר: <a href="/?spotter=kier.odnim"')
            self.assertContains(page, 'קייר אודנים')
            page = self.client.get(url + '?lang=en')
            self.assertContains(page, 'Spotter: <a href="/?spotter=kier.odnim&amp;lang=en"')
            self.assertContains(page, 'Kier Odnim')
            self.assertNotContains(page, 'ספוטר')
        self.assertContains(self.client.get('/observations/trips/?lang=he'), 'קייר אודנים')

    def test_the_photographers_own_card_still_credits_the_spotter(self):
        self.set_trip_spotter(self.kier)
        self.collection()
        self.client.force_login(self.manager)
        card = self.client.get('/trip/V/').content.decode().split('<article class="card">')[1].split('</article>')[0]
        self.assertNotIn('צילום:', card)
        self.assertIn('ספוטר: <bdi>קייר אודנים</bdi>', card)

    def test_a_spotter_known_by_his_first_name_only(self):
        self.set_trip_spotter(self.herbert)
        self.assertEqual(self.catalog()['spotters'], {'herbert': {'label': 'הרברט', 'label_en': 'Herbert'}})

    def test_catalog_carries_the_credited_spotter_and_never_the_phone(self):
        self.set_trip_spotter(self.kier)
        self.collection()
        response = self.client.get('/catalog.js')
        self.assertNotContains(response, '+63')
        catalog = self.catalog()
        self.assertEqual(catalog['species'][0]['samples'][0]['spotter'], 'kier.odnim')
        self.assertEqual(catalog['collections'][0]['spotter'], 'kier.odnim')

    def test_a_credited_spotter_cannot_be_deleted(self):
        self.set_trip_spotter(self.kier)
        with self.assertRaises(ProtectedError):
            self.kier.delete()

    def test_gallery_address(self):
        self.assertEqual(spotter_gallery_url(self.kier), '/?spotter=kier.odnim')
        self.assertContains(self.client.get('/'), 'id="spotterOptions"')


class PhotographerAsSpotterTests(SpotterCase):
    """Every photographer can be named as a spotter, but is credited as one only on someone else's pictures. Naming an
    observation's own photographer says he found it on his own: no spotter is mentioned, the trip's included. The
    samples admin sets this, or goes back to the trip's spotter, for many observations at once."""

    def setUp(self):
        super().setUp()
        self.bart = User.objects.create_user('bart.adams', first_name='בארט', last_name='אדמס', is_active=False)
        self.bart.groups.add(Group.objects.get_or_create(name='Macro photographer')[0])
        self.set_trip_spotter(self.kier)

    def test_photographers_are_offered(self):
        self.assertIn(self.bart, spotter_users())

    def test_found_by_the_photographer_himself(self):
        self.sample.spotter = self.manager
        self.sample.save()
        self.assertIsNone(self.fresh().credited_spotter)
        self.assertEqual(self.catalog()['spotters'], {})
        self.assertNotContains(self.client.get(f'/species/{self.species.areas.get().slug}/?lang=he'), 'ספוטר:')

    def test_a_photographer_who_found_it_for_someone_else(self):
        self.sample.spotter = self.bart
        self.sample.save()
        self.assertEqual(self.fresh().credited_spotter, self.bart)

    def test_a_trips_spotter_is_not_credited_on_his_own_pictures(self):
        self.set_trip_spotter(self.manager)
        self.assertIsNone(self.fresh().credited_spotter)

    def test_admin_actions(self):
        self.client.force_login(self.manager)
        url = '/admin/observations/sample/'
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {'action': 'found_by_photographer', '_selected_action': [self.sample.pk]})
        self.assertEqual(self.fresh().spotter, self.manager)
        self.assertIsNone(self.fresh().credited_spotter)
        self.client.post(url, {'action': 'spotter_of_trip', '_selected_action': [self.sample.pk]})
        self.assertEqual(self.fresh().credited_spotter, self.kier)


class SpotterFormTests(SpotterCase):
    """The spotter is an optional list of the spotter group on the observation form, the quick trip form and the trip's
    admin page. A post without the field changes nothing. A manager adds a spotter on /observations/spotters/new/: an
    inactive user without a password in the spotter group (not a photographer), family name optional."""

    def post_edit(self, **extra):
        data = {'kind': 'species', 'genus': 'Phyllidia', 'species': 'ocellata', 'trip': str(self.trip.pk), 'site': '',
                'video_url': 'https://youtu.be/aaaaaaaaaaa'}
        data.update(extra)
        self.assertEqual(self.client.post(f'/observations/{self.sample.pk}/edit/', data).status_code, 302)

    def test_observation_form(self):
        self.client.force_login(self.manager)
        field = self.client.get(f'/observations/{self.sample.pk}/edit/').context['form'].fields['spotter']
        self.assertEqual(set(field.queryset), {self.kier, self.herbert, self.manager})     # and the photographer himself
        self.assertFalse(field.required)
        self.post_edit(spotter=str(self.herbert.pk))
        self.assertEqual(self.fresh().spotter, self.herbert)
        self.post_edit()                                     # an older form without the field
        self.assertEqual(self.fresh().spotter, self.herbert)
        self.post_edit(spotter='')
        self.assertIsNone(self.fresh().spotter)

    def test_english_form_does_not_call_a_spotter_a_guest_photographer(self):
        self.client.force_login(self.manager)
        page = self.client.get(f'/observations/{self.sample.pk}/edit/?lang=en')
        self.assertContains(page, '>Kier Odnim</option>')
        self.assertContains(page, 'As on the dive trip')

    def test_a_member_may_name_a_spotter_but_not_add_one(self):
        self.client.force_login(User.objects.create_user('member', password='a-valid-password-927'))
        page = self.client.get('/observations/new/')
        self.assertIn(self.kier, page.context['form'].fields['spotter'].queryset)
        self.assertNotContains(page, 'id="spotter-add-link"')
        self.assertEqual(self.client.get('/observations/spotters/new/').status_code, 404)

    def test_a_current_spotter_outside_the_group_stays_offered(self):
        self.kier.groups.clear()
        self.assertNotIn(self.kier, spotter_users())
        self.assertIn(self.kier, spotter_users(also=[self.kier.pk]))

    def test_quick_trip_form(self):
        self.client.force_login(self.manager)
        self.client.post('/observations/trips/add/', {'region': self.region.pk, 'year': 2025, 'month': 3, 'title': 'T', 'code': 'T1',
                                                      'spotter': self.herbert.pk})
        self.assertEqual(DiveTrip.objects.get(code='T1').spotter, self.herbert)

    def test_trip_admin_offers_the_spotters_only(self):
        self.client.force_login(self.manager)
        page = self.client.get(f'/admin/observations/divetrip/{self.trip.pk}/change/')
        self.assertEqual(set(page.context['adminform'].form.fields['spotter'].queryset), {self.kier, self.herbert})

    def test_manager_adds_a_spotter(self):
        self.client.force_login(self.manager)
        response = self.client.post('/observations/spotters/new/', {'first_name': 'רון', 'first_name_en': 'Ron', 'phone': '+63 916 000 0000',
                                                                    'next': '/observations/new/?photographer=1'})
        user = User.objects.get(username='ron')
        self.assertRedirects(response, f'/observations/new/?photographer=1&spotter={user.pk}', fetch_redirect_response=False)
        self.assertFalse(user.is_active or user.has_usable_password())
        self.assertEqual([g.name for g in user.groups.all()], [SPOTTER_GROUP])
        self.assertEqual(user.profile.phone, '+63 916 000 0000')
        self.assertEqual(self.client.get(response.url).context['form'].initial['spotter'], user.pk)


class SpotterTransferTests(SpotterCase):
    """The spotter travels with the trips and samples tables by username (the users table goes first). A row from a file
    without the field keeps the destination's spotter; a spotter missing at the destination is reported."""

    def apply(self, doc):
        with patch('observations.table_transfer.create_backup', return_value=Path('test.sqlite3')):
            return apply(doc, fingerprint())

    def test_trip_round_trip(self):
        self.set_trip_spotter(self.kier)
        doc = export_table('trips')
        self.assertEqual(doc['rows'][0]['spotter'], 'kier.odnim')
        self.set_trip_spotter(None)
        self.apply(doc)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.spotter, self.kier)
        del doc['rows'][0]['spotter']
        self.assertEqual(plan(doc)[0]['action'], 'same')

    def test_trip_with_an_unknown_spotter_is_refused(self):
        doc = export_table('trips')
        doc['rows'][0]['spotter'] = 'nobody'
        with self.assertRaisesMessage(ValidationError, 'nobody'):
            plan(doc)

    def test_sample_round_trip(self):
        Sample.objects.filter(pk=self.sample.pk).update(spotter=self.herbert)
        doc = dict(export_table('samples'), media_mode='separate')
        self.assertEqual(doc['rows'][0]['spotter'], 'herbert')
        Sample.objects.filter(pk=self.sample.pk).update(spotter=None)
        self.apply(doc)
        self.assertEqual(self.fresh().spotter, self.herbert)
        doc['rows'][0]['spotter'] = ''
        self.apply(doc)
        self.assertIsNone(self.fresh().spotter)

    def test_an_older_sample_row_keeps_the_spotter(self):
        doc = dict(export_table('samples'), media_mode='separate')
        del doc['rows'][0]['spotter']
        Sample.objects.filter(pk=self.sample.pk).update(spotter=self.herbert)
        self.assertEqual(plan(doc)[0]['action'], 'same')

    def test_a_sample_with_an_unknown_spotter_is_skipped_with_a_reason(self):
        doc = dict(export_table('samples'), media_mode='separate')
        doc['rows'][0]['spotter'] = 'nobody'
        item = plan(doc)[0]
        self.assertEqual(item['action'], 'skipped')
        self.assertIn('nobody', item['reason'])
