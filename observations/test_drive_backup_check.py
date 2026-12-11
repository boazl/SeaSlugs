"""The monthly Google Drive check (scripts/drive_backup_check.py) finds every site file that is missing from the Drive
copy or differs from it (size, modification time beyond 2 seconds), files left in Drive's site sub-folders that the
site no longer has, and a database backup older than the Mac database. --apply copies with the modification time kept
and writes a verified database backup; a file Drive refuses to write (errno 35) is reported and the run goes on; leftovers are removed only with --delete. Its exclusions are the same as
copy_to_drive's, and it never touches Drive's Videos folder or the documents kept by hand at the top of Drive."""
import contextlib
import importlib.util
import io
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase

from .management.commands import copy_to_drive

_spec = importlib.util.spec_from_file_location('drive_backup_check', Path(settings.BASE_DIR) / 'scripts' / 'drive_backup_check.py')
check = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(check)


class DriveBackupCheckTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name) / 'site'; self.drive = Path(tmp.name) / 'drive'
        self.site.mkdir(); self.drive.mkdir()
        self.old = time.time() - 3600

    def write(self, root, relative, text='x', stamp=None):
        path = root / relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text)
        stamp = stamp or self.old; os.utime(path, (stamp, stamp)); return path

    def database(self, root, stamp):
        path = root / 'db.sqlite3'
        with sqlite3.connect(path) as db: db.execute('create table if not exists t (a)'); db.execute('insert into t values (1)')
        os.utime(path, (stamp, stamp)); return path

    def test_exclusions_match_copy_to_drive(self):
        self.assertEqual(check.SKIP_DIRS, copy_to_drive.SKIP_DIRS)
        self.assertEqual(check.SKIP_FILES, copy_to_drive.SKIP_FILES)
        self.assertEqual(check.MANIFEST, copy_to_drive.MANIFEST)

    def test_identical_copy(self):
        for root in (self.site, self.drive): self.write(root, 'observations/a.py'); self.write(root, 'README.md')
        report = check.compare(self.site, self.drive)
        self.assertEqual(report['identical'], 2); self.assertTrue(check.is_identical(report))

    def test_missing_different_leftover_and_excluded(self):
        self.write(self.site, 'observations/new.py')
        self.write(self.site, 'docs/SYSTEM.md', 'new text')
        self.write(self.drive, 'docs/SYSTEM.md', 'old')
        self.write(self.site, 'media/a.jpg'); self.write(self.drive, 'media/a.jpg', stamp=self.old - 100)
        self.write(self.drive, 'media/old-name.jpg')
        for name in ('.secret_key', '.env', '.git/HEAD', '.venv/bin/python', 'x/__pycache__/m.pyc', '.drive_copy_manifest.json'):
            self.write(self.site, name)
        self.write(self.drive, 'Videos/Trip/Video Output/old.mov')       # the videos are copy_to_drive's
        self.write(self.drive, 'Invoice.pdf')                            # a document kept by hand at the top
        report = check.compare(self.site, self.drive)
        self.assertEqual(report['missing'], [Path('observations/new.py')])
        self.assertEqual(sorted(report['different']), [Path('docs/SYSTEM.md'), Path('media/a.jpg')])
        self.assertEqual(report['leftover'], [Path('media/old-name.jpg')])
        self.assertFalse(check.is_identical(report))

    def test_apply_copies_keeps_times_and_leaves_leftovers_without_delete(self):
        self.write(self.site, 'observations/new.py', 'code')
        self.write(self.drive, 'observations/gone.py')
        report = check.compare(self.site, self.drive)
        check.apply(self.site, self.drive, report)
        copy = self.drive / 'observations/new.py'
        self.assertEqual(copy.read_text(), 'code')
        self.assertAlmostEqual(copy.stat().st_mtime, (self.site / 'observations/new.py').stat().st_mtime, delta=1)
        self.assertTrue((self.drive / 'observations/gone.py').exists())
        check.apply(self.site, self.drive, check.compare(self.site, self.drive), delete=True)
        self.assertFalse((self.drive / 'observations/gone.py').exists())
        self.assertTrue(check.is_identical(check.compare(self.site, self.drive)))

    def test_database_backup_when_stale(self):
        self.database(self.site, time.time())
        self.assertEqual(check.compare(self.site, self.drive)['database'], 'missing')
        self.database(self.drive, self.old)
        report = check.compare(self.site, self.drive)
        self.assertEqual(report['database'], 'stale')
        check.apply(self.site, self.drive, report)
        self.assertEqual(check.compare(self.site, self.drive)['database'], 'current')
        with sqlite3.connect(self.drive / 'db.sqlite3') as db: self.assertEqual(db.execute('select count(*) from t').fetchone()[0], 1)
        self.assertEqual(sorted(p.name for p in self.drive.iterdir()), ['db.sqlite3'])   # no journal or temporary file

    def test_main_exit_status(self):
        self.write(self.site, 'a.txt')
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(check.main([str(self.site), str(self.drive)]), 1)
            self.assertEqual(check.main([str(self.site), str(self.drive), '--apply']), 0)
        self.assertIn('IDENTICAL', out.getvalue())

    def test_refused_file_is_reported_and_the_run_goes_on(self):
        self.write(self.site, 'a.txt'); self.write(self.site, 'b.txt')
        real = check.copy_file
        def refuse(source, target):
            if target.name == 'a.txt': raise OSError(35, 'Resource deadlock avoided')
            real(source, target)
        with mock.patch.object(check, 'copy_file', refuse):
            failed = check.apply(self.site, self.drive, check.compare(self.site, self.drive))
        self.assertEqual(failed, [(Path('a.txt'), 'Resource deadlock avoided')])
        self.assertTrue((self.drive / 'b.txt').exists())
        self.assertEqual(check.compare(self.site, self.drive)['missing'], [Path('a.txt')])

    def test_overwrite_goes_through_a_temporary_name(self):
        self.write(self.site, 'a.txt', 'new'); self.write(self.drive, 'a.txt', 'old', stamp=self.old - 100)
        check.apply(self.site, self.drive, check.compare(self.site, self.drive))
        self.assertEqual((self.drive / 'a.txt').read_text(), 'new')
        self.assertEqual(sorted(p.name for p in self.drive.iterdir()), ['a.txt'])
