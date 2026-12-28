"""/admin/drive-backup/ -- the Google Drive copy of the site, from the admin page (only on the Mac).

Buttons, the same tools as the Mac's files (a third, "copy videos", also sits on /admin/drive-videos/):
- "check" runs scripts/drive_backup_check.py's comparison (report only): site files missing from Drive, different,
  left over in Drive, unreadable now (Drive online-only files), and whether the database backup is current.
- "copy" runs `manage.py copy_to_drive` (what `_Copy SeaSlugs to Google Drive.command` runs): only what changed
  since the last copy, the observations' video files included, a verified database backup. It can take minutes
  (videos), so it runs in the background; the page shows its output and refreshes itself until it is done.
- "copy videos" runs `copy_to_drive --videos-only`: only the observations' video files (those with a local file name
  and a YouTube link) that are missing or changed in Drive's Videos folder; then /admin/drive-videos/ reads their
  Drive ids once Google Drive has uploaded them.
The live site has no Drive folder: the page says so and does nothing there."""
import importlib.util
import io
import threading
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from .drive_videos import available, drive_root

LIST_LIMIT = 200
SCRIPT = Path(__file__).resolve().parent.parent / 'scripts' / 'drive_backup_check.py'
_state = {'running': False, 'videos_only': False, 'started': None, 'finished': None, 'log': '', 'error': ''}
_lock = threading.Lock()


def checker():
    """scripts/drive_backup_check.py (standard library only, not a package) as a module."""
    spec = importlib.util.spec_from_file_location('drive_backup_check', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ANSI = __import__('re').compile(r'\x1b\[[0-9;]*m')


class _Log(io.TextIOBase):
    def write(self, text):
        text = ANSI.sub('', text)
        with _lock:
            _state['log'] = (_state['log'] + text)[-200_000:]
        return len(text)


def _run_copy(videos_only=False):
    from django.core.management import call_command
    from django.db import connections
    try:
        args = ['--videos-only'] if videos_only else []
        # no_color: the terminal's colour codes ([36;1m ...) would show as text on the page
        call_command('copy_to_drive', *args, stdout=_Log(), stderr=_Log(), no_color=True)
    except Exception as error:                  # shown on the page; the next run continues where this one stopped
        with _lock:
            _state['error'] = f'{type(error).__name__}: {error}'
    finally:
        connections.close_all()
        with _lock:
            _state['running'] = False
            _state['finished'] = datetime.now()


def start_copy(videos_only=False):
    """Starts copy_to_drive (the videos only, or site + videos) in the background; False when one is running."""
    with _lock:
        if _state['running']:
            return False
        _state.update(running=True, videos_only=videos_only, started=datetime.now(), finished=None, log='', error='')
    threading.Thread(target=_run_copy, args=(videos_only,), name='copy-to-drive', daemon=True).start()
    return True


def copy_state():
    with _lock:
        return dict(_state)


@staff_member_required
def drive_backup(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    root = drive_root()
    if not available():
        return render(request, 'observations/drive_backup.html', {'unavailable': True, 'root': root})
    report = None
    if request.method == 'POST' and request.POST.get('action') in ('copy', 'copy-videos'):
        videos_only = request.POST.get('action') == 'copy-videos'
        start_copy(videos_only=videos_only)
        return redirect('drive-videos' if request.POST.get('next') == 'drive-videos' else 'drive-backup')
    if request.method == 'POST' and request.POST.get('action') == 'check':
        check = checker()
        raw = check.compare(settings.BASE_DIR, root)
        report = {'identical': raw['identical'], 'database': raw['database'],
                  'is_identical': check.is_identical(raw), 'limit': LIST_LIMIT,
                  'lists': [(key, len(raw[key]), [str(p) for p in raw[key][:LIST_LIMIT]])
                            for key in ('missing', 'different', 'leftover')],
                  'unreadable': [(str(p), why) for p, why in raw['unreadable'][:LIST_LIMIT]],
                  'unreadable_count': len(raw['unreadable'])}
    return render(request, 'observations/drive_backup.html', {'root': root, 'report': report, 'copy': copy_state()})
