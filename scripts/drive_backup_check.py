"""Monthly check that the Google Drive copy of the site is identical to the site folder on the Mac.

    python3 scripts/drive_backup_check.py SITE DRIVE              # report only
    python3 scripts/drive_backup_check.py SITE DRIVE --apply      # also copy what is missing or different
    python3 scripts/drive_backup_check.py SITE DRIVE --apply --delete   # and remove leftovers in Drive

Standard library only (no Django), so it runs anywhere the two folders are reachable -- the Mac, or the Linux
workspace of Claude's monthly scheduled task. It checks the same files `manage.py copy_to_drive` copies (the
exclusions below must stay equal to that command's SKIP_DIRS / SKIP_FILES; test_drive_backup_check enforces it):

- missing     in the site folder, not in Drive
- different   size differs, or modification time differs by more than 2 seconds
- leftover    in one of Drive's site sub-folders but no longer in the site folder (a renamed or deleted file).
              Files at the top of the Drive folder that are not part of the site (documents kept there by hand)
              and the Videos folder are never leftovers.
- database    db.sqlite3 in Drive is a verified online backup; it is stale when the Mac database is newer.

--apply copies with the modification time kept (shutil.copy2), so a later copy_to_drive run sees the copies as
identical and skips them; the database is written through the SQLite backup API and checked with
PRAGMA integrity_check. --delete removes leftovers (only with --apply). The videos (Drive's Videos folder) need the
database's observations and are copied by `_Copy SeaSlugs to Google Drive.command`, not here.
Exit status: 0 when the copy is identical after the run, 1 when differences remain.
"""
import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

VIDEOS = 'Videos'
SKIP_DIRS = {'.venv', '.git', '__pycache__', VIDEOS}
MANIFEST = '.drive_copy_manifest.json'
SKIP_FILES = {'.env', '.secret_key', '.DS_Store', 'db.sqlite3', MANIFEST}
MTIME_SLACK = 2


def skipped_file(name):
    return name in SKIP_FILES or name.startswith('db.sqlite3-journal') or name.endswith('.pyc')


def site_files(site):
    """Relative paths of every site file the Drive copy must hold."""
    found = []
    for folder, dirs, files in os.walk(site):
        relative = Path(folder).relative_to(site)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        found += [relative / name for name in sorted(files) if not skipped_file(name)]
    return found


def same(source, target):
    a, b = source.stat(), target.stat()
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) <= MTIME_SLACK


def compare(site, drive):
    """{'identical': n, 'missing': [...], 'different': [...], 'leftover': [...], 'unreadable': [...], 'database': str}"""
    site, drive = Path(site), Path(drive)
    report = {'identical': 0, 'missing': [], 'different': [], 'leftover': [], 'unreadable': []}
    wanted = site_files(site)
    for relative in wanted:
        target = drive / relative
        try:
            if same(site / relative, target): report['identical'] += 1
            else: report['different'].append(relative)
        except FileNotFoundError:
            report['missing'].append(relative)
        except OSError as error:                        # Drive may refuse an online-only file's details
            report['unreadable'].append((relative, error.strerror))
    wanted_set = set(wanted)
    for top in sorted(p for p in drive.iterdir() if p.is_dir() and p.name not in SKIP_DIRS and (site / p.name).is_dir()):
        for folder, dirs, files in os.walk(top):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in files:
                relative = (Path(folder) / name).relative_to(drive)
                if not skipped_file(name) and not name.startswith('Icon') and relative not in wanted_set: report['leftover'].append(relative)
    report['leftover'].sort()
    database, backup = site / 'db.sqlite3', drive / 'db.sqlite3'
    if not database.is_file(): report['database'] = 'none'
    elif not backup.is_file(): report['database'] = 'missing'
    elif database.stat().st_mtime > backup.stat().st_mtime + MTIME_SLACK: report['database'] = 'stale'
    else: report['database'] = 'current'
    return report


def backup_database(database, target):
    """A verified online SQLite backup, built in a temporary folder (SQLite needs to create and delete its journal
    there, which a synced or restricted folder may refuse) and then copied over `target`."""
    with tempfile.TemporaryDirectory() as folder:
        temporary = Path(folder) / 'db.sqlite3'
        with sqlite3.connect(f'file:{database}?mode=ro', uri=True) as src, sqlite3.connect(str(temporary)) as dst: src.backup(dst)
        with sqlite3.connect(str(temporary)) as check:
            if check.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise RuntimeError('backup failed integrity_check')
        stamp = Path(database).stat().st_mtime
        os.utime(temporary, (stamp, stamp))             # the backup carries the database's time: "current" next run
        copy_file(temporary, Path(target))


def copy_file(source, target):
    """Copy with the modification time kept, through a temporary name: Google Drive refuses to open an existing
    online-only file for writing (errno 35, "Resource deadlock avoided") but accepts a new file renamed over it."""
    temporary = target.with_name(f'.{target.name}.part')
    shutil.copy2(source, temporary)
    os.replace(temporary, target)


def apply(site, drive, report, delete=False):
    """Copy the missing and different files, refresh the database backup, remove leftovers with delete=True.
    Returns [(relative path, reason)] of what could not be done (the run goes on)."""
    site, drive = Path(site), Path(drive)
    failed = []
    for relative in report['missing'] + report['different']:
        target = drive / relative
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            copy_file(site / relative, target)
        except OSError as error:                        # e.g. errno 35 while Drive syncs: left for the next run
            failed.append((relative, error.strerror))
    if report['database'] in ('missing', 'stale'):
        try: backup_database(site / 'db.sqlite3', drive / 'db.sqlite3')
        except (OSError, sqlite3.Error, RuntimeError) as error: failed.append((Path('db.sqlite3'), str(error)))
    if delete:
        for relative in report['leftover']:
            try: (drive / relative).unlink()
            except OSError as error: failed.append((relative, error.strerror))
    return failed


def is_identical(report):
    return not (report['missing'] or report['different'] or report['leftover'] or report['unreadable']) and report['database'] in ('current', 'none')


def print_report(report, out=None):
    out = out or sys.stdout
    print(f"identical {report['identical']} · missing {len(report['missing'])} · different {len(report['different'])} · "
          f"leftover {len(report['leftover'])} · unreadable {len(report['unreadable'])} · database {report['database']}", file=out)
    for key in ('missing', 'different', 'leftover'):
        for relative in report[key]: print(f'  {key}: {relative}', file=out)
    for relative, why in report['unreadable']: print(f'  unreadable: {relative} ({why})', file=out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('site'); parser.add_argument('drive')
    parser.add_argument('--apply', action='store_true'); parser.add_argument('--delete', action='store_true')
    opts = parser.parse_args(argv)
    if not Path(opts.drive).is_dir(): parser.error(f'the Drive folder does not exist: {opts.drive}')
    report = compare(opts.site, opts.drive)
    print('Before:' if opts.apply else 'Report:'); print_report(report)
    if opts.apply:
        for relative, why in apply(opts.site, opts.drive, report, delete=opts.delete):
            print(f'  failed: {relative} ({why})')
        report = compare(opts.site, opts.drive)
        print('After:'); print_report(report)
    print('IDENTICAL' if is_identical(report) else 'DIFFERENCES REMAIN')
    return 0 if is_identical(report) else 1


if __name__ == '__main__':
    sys.exit(main())
