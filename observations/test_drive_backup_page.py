"""/admin/drive-backup/ (superusers only; only where the Google Drive folder exists, i.e. on the Mac): "check" shows
scripts/drive_backup_check.py's comparison of the site folder and its Drive copy without changing anything; "copy"
runs `copy_to_drive` in the background (one run at a time) and the page shows its output; the admin page has the
tool's card."""
import os
import tempfile
import threading
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from . import drive_backup_views


class Fixture(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser('boss', password='pw-test-12345')
        self.client.force_login(self.boss)


class DriveBackupPageTests(Fixture):
    def test_the_admin_page_has_the_card(self):
        html = self.client.get('/admin/').content.decode()
        self.assertIn('href="/admin/drive-backup/"', html)
        self.assertIn('גיבוי ל-Google Drive', html)

    def test_only_superusers(self):
        staff = User.objects.create_user('staff', password='pw-test-12345', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get('/admin/drive-backup/').status_code, 403)

    def test_without_the_drive_folder_it_says_so(self):
        with mock.patch.object(drive_backup_views, 'available', return_value=False):
            html = self.client.get('/admin/drive-backup/').content.decode()
        self.assertIn('תיקיית Google Drive לא נמצאת במחשב הזה', html)
        self.assertNotIn('name="action" value="copy"', html)

    def test_check_reports_without_changing_anything(self):
        with tempfile.TemporaryDirectory() as site, tempfile.TemporaryDirectory() as drive:
            Path(site, 'docs').mkdir(); Path(site, 'docs', 'a.md').write_text('a')
            Path(site, 'docs', 'b.md').write_text('b')
            Path(drive, 'docs').mkdir(); Path(drive, 'docs', 'old.md').write_text('old')
            before = sorted(os.listdir(Path(drive, 'docs')))
            with override_settings(BASE_DIR=Path(site)), \
                    mock.patch.object(drive_backup_views, 'available', return_value=True), \
                    mock.patch.object(drive_backup_views, 'drive_root', return_value=Path(drive)):
                html = self.client.post('/admin/drive-backup/', {'action': 'check'}).content.decode()
            self.assertEqual(sorted(os.listdir(Path(drive, 'docs'))), before)
        self.assertIn('חסרים ב-Drive (2)', html)
        self.assertIn('docs/a.md', html)
        self.assertIn('עודפים ב-Drive (כבר לא קיימים במק) (1)', html)
        self.assertIn('docs/old.md', html)


class DriveBackupCopyTests(Fixture):
    def tearDown(self):
        drive_backup_views._state.update(running=False, videos_only=False, started=None, finished=None, log='', error='')

    def test_copy_runs_copy_to_drive_in_the_background_and_shows_its_output(self):
        done = threading.Event()

        def fake(name, *args, stdout=None, stderr=None, no_color=False):
            self.assertEqual(name, 'copy_to_drive')
            stdout.write('copied 3 files (0.0 GB), unchanged 9, deleted 0.')
            done.set()

        with mock.patch.object(drive_backup_views, 'available', return_value=True), \
                mock.patch.object(drive_backup_views, 'drive_root', return_value=Path(tempfile.gettempdir())), \
                mock.patch('django.core.management.call_command', side_effect=fake):
            response = self.client.post('/admin/drive-backup/', {'action': 'copy'})
            self.assertEqual(response.status_code, 302)
            self.assertTrue(done.wait(5))
            for thread in threading.enumerate():
                if thread.name == 'copy-to-drive':
                    thread.join(5)
            html = self.client.get('/admin/drive-backup/').content.decode()
        self.assertIn('copied 3 files', html)
        self.assertIn('הסתיימה', html)

    def test_one_copy_at_a_time(self):
        drive_backup_views._state['running'] = True
        self.assertFalse(drive_backup_views.start_copy())


class DriveVideosCopyTests(Fixture):
    """"Copy videos" (on /admin/drive-videos/ and /admin/drive-backup/) runs copy_to_drive --videos-only in the
    background and comes back to the page it was pressed on, which shows the progress."""

    def tearDown(self):
        drive_backup_views._state.update(running=False, videos_only=False, started=None, finished=None, log='', error='')

    def run_copy(self, data):
        calls = []
        done = threading.Event()

        def fake(name, *args, stdout=None, stderr=None, no_color=False):
            self.assertTrue(no_color)
            calls.append((name, args))
            stdout.write('\x1b[36;1mVideos -> copied 2 files\x1b[0m')
            done.set()

        with mock.patch.object(drive_backup_views, 'available', return_value=True), \
                mock.patch.object(drive_backup_views, 'drive_root', return_value=Path(tempfile.gettempdir())), \
                mock.patch('django.core.management.call_command', side_effect=fake):
            response = self.client.post('/admin/drive-backup/', data)
            self.assertTrue(done.wait(5))
            for thread in threading.enumerate():
                if thread.name == 'copy-to-drive':
                    thread.join(5)
        return response, calls

    def test_copy_videos_runs_videos_only_and_returns_to_the_drive_videos_page(self):
        response, calls = self.run_copy({'action': 'copy-videos', 'next': 'drive-videos'})
        self.assertEqual(calls, [('copy_to_drive', ('--videos-only',))])
        self.assertEqual(response['Location'], '/admin/drive-videos/')
        self.assertTrue(drive_backup_views.copy_state()['videos_only'])

    def test_the_drive_videos_page_has_the_button_and_shows_the_progress(self):
        self.run_copy({'action': 'copy-videos', 'next': 'drive-videos'})
        with mock.patch('observations.drive_video_views.available', return_value=True), \
                mock.patch('observations.drive_video_views.scan', return_value=[]), \
                mock.patch('observations.drive_video_views.pending_local_files',
                           return_value={'matches': [], 'no_file': [], 'no_folder': []}):
            html = self.client.get('/admin/drive-videos/').content.decode()
        self.assertIn('name="action" value="copy-videos"', html)
        self.assertIn('העתקת הסרטונים החסרים ל-Google Drive', html)
        self.assertIn('העתקת סרטונים ל-Google Drive — הסתיימה', html)
        self.assertIn('Videos -&gt; copied 2 files', html)
        self.assertNotIn('[36;1m', html)                 # no terminal colour codes on the page

    def test_the_full_copy_still_copies_site_and_videos(self):
        response, calls = self.run_copy({'action': 'copy'})
        self.assertEqual(calls, [('copy_to_drive', ())])
        self.assertEqual(response['Location'], '/admin/drive-backup/')
