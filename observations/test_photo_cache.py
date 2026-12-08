import json
import tempfile
from io import BytesIO
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from PIL import Image

from .models import Country, DiveTrip, Region, Sample, Sea, Species
from .photos import THUMB_SIZE, photo_url


class PhotoCacheTests(TestCase):
    """Gallery photos load fast: the catalog's card picture is a small cached copy (?size=thumb, THUMB_SIZE px, kept
    under MEDIA_ROOT/cache/thumbs/ and never listed by the image manager); a public photo at its current version (?v=
    image hash) is sent "public, max-age=1 year, immutable" with an ETag, and a repeated request gets 304; a new photo
    gets a new address; a photo that is not public (pending) stays "private, no-store"."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        o = override_settings(MEDIA_ROOT=self.tmp.name); o.enable(); self.addCleanup(o.disable)
        self.owner = User.objects.create_user('owner', password='x')
        country = Country.objects.create(name='Philippines'); sea = Sea.objects.create(name='South China Sea')
        trip = DiveTrip.objects.create(code='V', title='v', year=2026, month=1, country=country,
                                       region=Region.objects.create(name='Romblon', country=country, sea=sea))
        sp = Species.objects.create(scientific_name='Aplysia argus', genus='Aplysia', species='argus')
        out = BytesIO(); Image.effect_noise((1920, 1080), 60).convert('RGB').save(out, 'JPEG', quality=95)
        self.sample = Sample(owner=self.owner, species=sp, trip=trip)
        self.sample.image.save('v-aplysia-argus.jpg', ContentFile(out.getvalue()), save=False)
        self.sample.save_reviewed()
        self.sample.refresh_from_db()

    def test_catalog_cards_use_a_small_cached_copy(self):
        catalog = json.loads(self.client.get('/catalog.js').content.decode().removeprefix('window.SEASLUGS = ').removesuffix(';'))
        entry = catalog['species'][0]
        self.assertEqual(entry['image_url'], photo_url(self.sample))
        self.assertEqual(entry['thumbnail'], photo_url(self.sample, thumb=True))
        full = self.client.get(entry['image_url']); big = b''.join(full.streaming_content)
        small_response = self.client.get(entry['thumbnail']); small = b''.join(small_response.streaming_content)
        with Image.open(BytesIO(small)) as image:
            self.assertEqual(max(image.size), THUMB_SIZE)
        self.assertLess(len(small), len(big) / 3)
        cached = list((Path(self.tmp.name) / 'cache' / 'thumbs').glob('*.jpg'))
        self.assertEqual(len(cached), 1)
        from .image_manager import files
        self.assertNotIn('cache/', ' '.join(r['name'] for r in files()))

    def test_public_photo_is_cached_by_the_browser_and_revalidated(self):
        url = photo_url(self.sample)
        self.assertIn('?v=' + self.sample.image_hash[:10], url)
        response = self.client.get(url)
        self.assertEqual(response['Cache-Control'], 'public, max-age=31536000, immutable')
        etag = response['ETag']; response.close()
        self.assertEqual(self.client.get(url, HTTP_IF_NONE_MATCH=etag).status_code, 304)
        old = self.client.get(f'/observations/{self.sample.pk}/photo/?v=0000000000')   # an old version's address
        self.assertEqual(old['Cache-Control'], 'public, max-age=300'); old.close()

    def test_a_photo_that_is_not_public_is_never_cached(self):
        Sample.objects.filter(pk=self.sample.pk).update(status='pending')
        self.client.force_login(self.owner)
        response = self.client.get(photo_url(self.sample, thumb=True))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'private, no-store'); response.close()
        self.client.logout()
        self.assertEqual(self.client.get(photo_url(self.sample)).status_code, 404)
