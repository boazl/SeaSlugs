"""The Samples admin list finds a dive trip by photographer, country, place and year."""
from django.contrib.auth.models import User
from django.test import TestCase

from .models import Country, DiveTrip, Region, Sample, Sea, Species


class SampleTripFilterTests(TestCase):
    """Four lists stand above the trip list: photographer, country, place (region), year. Each narrows the observations
    and the trips offered, and offers only the values the other lists leave. Choosing in one keeps the others and lets
    go of the trip chosen before. The trips are listed newest first, by code, date and place."""

    def setUp(self):
        self.boaz = User.objects.create_superuser('boss', 'b@example.com', 'a-valid-password-927', first_name='בעז', last_name='ליבס')
        self.ofer = User.objects.create_user('ofer', first_name='עפר', last_name='בן-צבי')
        sea = Sea.objects.create(name='ים')
        self.israel, self.phil = Country.objects.create(name='ישראל'), Country.objects.create(name='פיליפינים')
        self.eilat = Region.objects.create(name='אילת', country=self.israel, sea=sea)
        self.anilao = Region.objects.create(name='אנילאו', country=self.phil, sea=sea)
        self.romblon = Region.objects.create(name='רומבלון', country=self.phil, sea=sea)
        self.trips, self.samples = {}, {}
        for i, (code, region, year, owner) in enumerate((('V', self.romblon, 2026, self.boaz), ('H', self.anilao, 2025, self.boaz),
                                                         ('J', self.eilat, 2026, self.ofer), ('D', self.anilao, 2019, self.boaz))):
            trip = DiveTrip.objects.create(title=f'Trip {code}', code=code, year=year, month=3, country=region.country, region=region)
            sample = Sample(owner=owner, trip=trip, video_url=f'https://youtu.be/aaaaaaaaaa{i}',
                            species=Species.objects.create(scientific_name=f'Genus species{code.lower()}'))
            sample.save_reviewed()
            self.trips[code], self.samples[code] = trip, sample
        self.client.force_login(self.boaz)

    def open(self, **params):
        response = self.client.get('/admin/observations/sample/', params)
        self.assertEqual(response.status_code, 200)
        cl = response.context['cl']
        specs = {f.parameter_name: list(f.choices(cl)) for f in cl.filter_specs if hasattr(f, 'parameter_name')}
        return {s.trip.code for s in cl.result_list}, specs

    def names(self, choices):
        return [c['display'] for c in choices][1:]           # without "all"

    def test_every_list_without_a_choice(self):
        found, specs = self.open()
        self.assertEqual(found, {'V', 'H', 'J', 'D'})
        self.assertEqual(self.names(specs['year']), ['2026', '2025', '2019'])
        self.assertEqual(self.names(specs['photographer']), ['בעז ליבס', 'עפר בן-צבי'])
        self.assertEqual(self.names(specs['trip'])[-1], 'D · 3/2019 · אנילאו · Trip D')

    def test_country_narrows_places_years_and_trips(self):
        found, specs = self.open(country=self.phil.pk)
        self.assertEqual(found, {'V', 'H', 'D'})
        self.assertEqual(self.names(specs['region']), ['אנילאו', 'רומבלון'])
        self.assertEqual([n[0] for n in self.names(specs['trip'])], ['V', 'H', 'D'])
        self.assertEqual(self.names(specs['photographer']), ['בעז ליבס'])
        self.assertEqual(self.names(specs['country']), ['ישראל', 'פיליפינים'])      # the country itself can still be changed

    def test_combined(self):
        found, specs = self.open(photographer=self.boaz.pk, region=self.anilao.pk, year=2025)
        self.assertEqual(found, {'H'})
        self.assertEqual(self.names(specs['trip']), ['H · 3/2025 · אנילאו · Trip H'])

    def test_a_new_choice_keeps_the_others_and_drops_the_trip(self):
        _, specs = self.open(country=self.phil.pk, trip=self.trips['V'].pk)
        link = next(c for c in specs['year'] if c['display'] == '2025')['query_string']
        self.assertIn('year=2025', link)
        self.assertIn(f'country={self.phil.pk}', link)
        self.assertNotIn('trip=', link)
        self.assertNotIn('country=', specs['country'][0]['query_string'])

    def test_a_link_to_one_trip_and_a_broken_value(self):
        self.assertEqual(self.open(trip=self.trips['J'].pk)[0], {'J'})
        self.assertEqual(self.open(year='abc')[0], {'V', 'H', 'J', 'D'})
