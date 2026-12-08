from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
import io, tempfile
from PIL import Image

from .models import Country, DiveTrip, Region, Sample, Sea, Species


def jpeg(color):
    out = io.BytesIO(); Image.new('RGB', (40, 30), color).save(out, 'JPEG'); return out.getvalue()


class GalleryImageHandoverTests(TestCase):
    """Deleting an observation whose photo a trip's collection shows (gallery_source) hands the collection the photo of
    another active observation of the trip, or none when there is no other: a collection must never point at a deleted
    observation's photo, which leaves it with no media and makes the samples table transfer refuse it. Migration 0142
    repairs the Lady Elliot Island collection (trip Z1) left pointing at its deleted Aplysia dactylomela."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        o = override_settings(MEDIA_ROOT=self.tmp.name); o.enable(); self.addCleanup(o.disable)
        self.owner = User.objects.create_user('owner', password='x')
        country = Country.objects.create(name='Australia'); sea = Sea.objects.create(name='Coral Sea')
        self.trip = DiveTrip.objects.create(code='Z1', title='Lady Elliot', year=1998, country=country,
                                            region=Region.objects.create(name='Lady Elliot', country=country, sea=sea))
        self.samples = []
        for name, color in (('Aplysia dactylomela', 'red'), ('Aplysia argus', 'blue')):
            sp = Species.objects.create(scientific_name=name, genus='Aplysia', species=name.split()[1])
            s = Sample(owner=self.owner, species=sp, trip=self.trip)
            s.image.save(f'z1-{name.split()[1]}.jpg', ContentFile(jpeg(color)), save=False); s.save_reviewed()
            self.samples.append(s)
        self.collection = Sample(owner=self.owner, kind=Sample.Kind.COLLECTION, trip=self.trip, title='Lady Elliot - 1998',
                                 gallery_source=self.samples[0], image=self.samples[0].image.name)
        self.collection.save_reviewed()

    def test_deleting_the_source_hands_over_another_photo(self):
        self.samples[0].soft_delete(self.owner)
        self.collection.refresh_from_db()
        self.assertEqual(self.collection.gallery_source_id, self.samples[1].pk)
        self.assertEqual(self.collection.image.name, self.samples[1].image.name)
        self.samples[1].soft_delete(self.owner)
        self.collection.refresh_from_db()
        self.assertIsNone(self.collection.gallery_source_id)

    def test_migration_repairs_the_stale_collection(self):
        m = import_module('observations.migrations.0142_lady_elliot_collection_photo')
        Sample.objects.filter(pk=self.collection.pk).update(transfer_id=m.COLLECTION)
        Sample.objects.filter(pk=self.samples[0].pk).update(transfer_id=m.DELETED, deleted_at='2026-11-21T13:01:44Z')
        Sample.objects.filter(pk=self.samples[1].pk).update(transfer_id=m.ARGUS)
        m.forwards(apps, None); m.forwards(apps, None)
        self.collection.refresh_from_db()
        self.assertEqual((self.collection.gallery_source_id, self.collection.image.name),
                         (self.samples[1].pk, self.samples[1].image.name))
