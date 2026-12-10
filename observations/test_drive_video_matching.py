"""Video observations without a local file name.

- /admin/local-videos/ lists exactly the trips that have at least one live observation with a YouTube video -- also a
  trip that has observations without a video (it used to be left out, so the Romblon trip and its 120 videos were
  missing), and never a trip with no observations (they used to be listed with 0 videos).
- /admin/drive-videos/ lists the video observations that have no local file name (the Drive id scan cannot see
  them): those whose file is in the trip's Mac folder are matched by name with the "match" button (file names only,
  never replacing one, after a backup), the others are listed as "no file of that name" or "no folder for the trip".
  After matching, the Drive id scan finds their copies.
"""
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .drive_videos import scan, UPDATE
from .local_videos import pending_local_files
from .models import Country, DiveTrip, Region, Sample, Sea, Species

NEW = '1NewNewNewNewNew'


class VideoMatchingTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('admin', password='testing')
        country = Country.objects.create(name='Philippines'); sea = Sea.objects.create(name='Indo Pacific')
        region = Region.objects.create(name='Romblon', country=country, sea=sea)
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'home'; self.drive = Path(tmp.name) / 'drive'
        folder = self.home / 'Romblon Island' / 'Video Output'; folder.mkdir(parents=True)
        copies = self.drive / 'Videos' / 'Romblon Island' / 'Video Output'; copies.mkdir(parents=True)
        for name in ('Plocamopherus sp. 5.mov', 'Plocamopherus ceylonicus.mov'):
            (folder / name).write_bytes(b'v'); (copies / name).write_bytes(b'v')
        env = patch.dict('os.environ', {'HOME': str(self.home)}); env.start(); self.addCleanup(env.stop)
        root = patch('observations.management.commands.copy_to_drive.DRIVE_ROOT', str(self.drive)); root.start(); self.addCleanup(root.stop)
        xattr = patch('observations.drive_videos.drive_id', return_value=NEW); xattr.start(); self.addCleanup(xattr.stop)
        backup = patch('observations.drive_video_views.create_backup'); backup.start(); self.addCleanup(backup.stop)
        self.trip = DiveTrip.objects.create(code='V', title='Romblon 2026', year=2026, country=country, region=region,
                                            local_video_folder=str(folder))
        self.no_folder = DiveTrip.objects.create(code='X', title='No folder 2025', year=2025, country=country, region=region)
        self.empty = DiveTrip.objects.create(code='E', title='Empty trip 2024', year=2024, country=country, region=region)

        def sample(trip, name, video=True, **extra):
            genus, epithet = name.split(' ', 1)
            species = Species.objects.get_or_create(scientific_name=name, defaults={'genus': genus, 'species': epithet, 'author': ''})[0]
            s = Sample(owner=self.admin, trip=trip, species=species, video_url='https://youtu.be/%011d' % Sample.objects.count() if video else '',
                       image='' if video else 'observations/x.jpg', **extra)
            Sample.save_base(s); return s
        self.sp5 = sample(self.trip, 'Plocamopherus sp. 5')
        self.ceylonicus = sample(self.trip, 'Plocamopherus ceylonicus')
        self.nofile = sample(self.trip, 'Chromodoris lochi')
        sample(self.trip, 'Chromodoris annae', video=False)          # an observation without a video on the same trip
        self.elsewhere = sample(self.no_folder, 'Chromodoris willani')
        self.client.force_login(self.admin)

    def test_local_videos_lists_the_right_trips(self):
        summary = self.client.get('/admin/local-videos/').context['summary']
        self.assertEqual({row['trip'].code: row['total'] for row in summary}, {'V': 3, 'X': 1})

    def test_pending_files(self):
        pending = pending_local_files()
        self.assertEqual(sorted((s.pk, n) for s, n in pending['matches']),
                         sorted([(self.sp5.pk, 'Plocamopherus sp. 5.mov'), (self.ceylonicus.pk, 'Plocamopherus ceylonicus.mov')]))
        self.assertEqual(pending['no_file'], [self.nofile]); self.assertEqual(pending['no_folder'], [self.elsewhere])

    def test_drive_page_matches_then_the_scan_finds_the_copies(self):
        self.assertEqual(scan(), [])                                    # no local file names: the scan sees nothing
        html = self.client.get('/admin/drive-videos/').content.decode()
        self.assertIn('שיוך 2 קבצים', html); self.assertIn('Plocamopherus sp. 5.mov', html)
        self.assertIn('אין בתיקיית המסע קובץ בשם המתאים (1)', html); self.assertIn('No folder 2025 [X]', html)
        self.client.post('/admin/drive-videos/', {'action': 'match'})
        self.sp5.refresh_from_db(); self.nofile.refresh_from_db()
        self.assertEqual((self.sp5.local_video_file, self.nofile.local_video_file), ('Plocamopherus sp. 5.mov', ''))
        self.assertEqual({r['sample'].pk: r['action'] for r in scan()}, {self.sp5.pk: UPDATE, self.ceylonicus.pk: UPDATE})
        self.client.post('/admin/drive-videos/')
        self.sp5.refresh_from_db(); self.assertEqual(self.sp5.drive_video_id, NEW)

    def test_match_never_replaces_a_file_name(self):
        Sample.objects.filter(pk=self.sp5.pk).update(local_video_file='Other.mov')
        self.client.post('/admin/drive-videos/', {'action': 'match'})
        self.sp5.refresh_from_db(); self.assertEqual(self.sp5.local_video_file, 'Other.mov')
