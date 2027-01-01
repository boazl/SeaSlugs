from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Country, Sea, Region, DiveTrip, Species, Sample, SpeciesArea


class VideoFirstMainObservationTests(TestCase):
    """The main observation of a species in an area is always one with a video, when there is one: with a photo too
    before a video-only one, and before any photo-only one, however old. A manager's own choice still wins. (Phyllidia
    varicosa: the card showed a play mark for the Romblon video, but its page opened with the Anilao photo.)"""

    def setUp(self):
        self.manager = get_user_model().objects.create_superuser('admin', password='testing')
        self.country = Country.objects.create(name='Philippines')
        self.sea = Sea.objects.create(name='South China Sea')
        self.region = Region.objects.create(name='Anilao', country=self.country, sea=self.sea)
        self.species = Species.objects.create(scientific_name='Phyllidia varicosa', genus='Phyllidia',
                                              species='varicosa', author='Lamarck, 1801')
        self.year = 2020

    def _sample(self, video='', image=''):
        """A published observation; its media are written directly, then the area is refreshed as a save does."""
        self.year += 1
        trip = DiveTrip.objects.create(title=f'Trip {self.year}', year=self.year, country=self.country, region=self.region)
        s = Sample(owner=self.manager, trip=trip, kind=Sample.Kind.SPECIES, species=self.species,
                   video_url=f'https://youtu.be/{video or "x" * 11}')
        s.save_reviewed(self.manager, approve=True)
        Sample.objects.filter(pk=s.pk).update(video_url=f'https://youtu.be/{video}' if video else '', image=image)
        return s

    def _pick(self):
        return SpeciesArea.pick_defining_sample(self.species.pk, self.country.pk, self.sea.pk)

    def test_video_only_comes_before_an_older_photo(self):
        self._sample(image='observations/old.jpg')
        video = self._sample(video='11111111111')
        self.assertEqual(self._pick(), video)

    def test_video_with_photo_comes_before_an_older_video_only(self):
        self._sample(video='11111111111')
        both = self._sample(video='22222222222', image='observations/both.jpg')
        self.assertEqual(self._pick(), both)

    def test_oldest_among_equals_and_photo_when_no_video(self):
        first = self._sample(image='observations/a.jpg')
        self._sample(image='observations/b.jpg')
        self.assertEqual(self._pick(), first)

    def test_adding_a_video_observation_takes_over_the_card(self):
        self._sample(image='observations/old.jpg')
        SpeciesArea.rebuild()
        trip = DiveTrip.objects.create(title='Romblon', year=2026, country=self.country, region=self.region)
        video = Sample(owner=self.manager, trip=trip, kind=Sample.Kind.SPECIES, species=self.species,
                       video_url='https://youtu.be/33333333333')
        video.save_reviewed(self.manager, approve=True)
        self.assertEqual(SpeciesArea.objects.get(species=self.species).defining_sample, video)

    def test_managers_choice_still_wins(self):
        photo = self._sample(image='observations/old.jpg')
        self._sample(video='11111111111')
        SpeciesArea.objects.filter(species=self.species).update(chosen_sample=photo)
        self.assertEqual(self._pick(), photo)

    def test_next_candidate_prefers_a_video(self):
        main = self._sample(video='11111111111')
        video = self._sample(video='22222222222')
        self._sample(image='observations/newest.jpg')
        found = SpeciesArea.next_candidate(self.species.pk, self.country.pk, self.sea, main.pk)
        self.assertEqual(found['sample'], video)
