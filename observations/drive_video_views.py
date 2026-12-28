"""/admin/drive-videos/ -- re-read the Google Drive ids of the local video copies (drive_videos.py).

GET shows the scan (what would change); "update" scans again, backs up and saves the new ids and empties the ids of
copies that are gone. Only on the Mac: the live site has no Drive folder and gets the ids by the samples table
transfer.

The scan sees only observations that have a local file name (Sample.local_video_file), so the page first lists the
video observations that have none: those whose file is in their trip's Mac folder are matched by name with the
"match" button (the same matching as match_local_videos / _Match local videos.command, file names only, never
replacing one), and the rest are listed with the reason (no file of that name, or no folder for the trip)."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect

from .drive_videos import scan, apply, available, drive_root, SAME, UPDATE, CLEAR, WAITING, MISSING
from .local_videos import pending_local_files
from .table_transfer import create_backup


@staff_member_required
def drive_videos(request):
    if not request.user.is_superuser: raise PermissionDenied
    if not available():
        return render(request, 'observations/drive_videos.html', {'unavailable': True, 'root': drive_root()})
    from .drive_backup_views import copy_state
    if request.method == 'POST' and request.POST.get('action') == 'match':
        from django.db import transaction
        from .models import Sample
        matches = pending_local_files()['matches']
        if matches:
            create_backup()
            with transaction.atomic():
                for sample, name in matches:
                    # only this one column, only while still empty -- no save() side effects
                    Sample.objects.filter(pk=sample.pk, local_video_file='').update(local_video_file=name)
            messages.success(request, f'שויכו {len(matches)} קבצי סרטון מקומיים לתצפיות. עכשיו הסריקה למטה מוצאת את העותקים שלהם ב-Drive.')
        else:
            messages.info(request, 'אין קבצים חדשים לשייך.')
        return redirect('drive-videos')
    if request.method == 'POST':
        rows = scan()
        if any(r['action'] in (UPDATE, CLEAR) for r in rows):
            create_backup()
            count = apply(rows)
            messages.success(request, f'עודכנו {count} מזהי Google Drive. כדי שהשינוי יגיע לאתר החי — העבר את טבלת התצפיות (samples).')
        else:
            messages.info(request, 'אין שינויים לשמור.')
        return redirect('drive-videos')
    rows = scan()
    groups = {action: [r for r in rows if r['action'] == action] for action in (UPDATE, CLEAR, WAITING, MISSING)}
    return render(request, 'observations/drive_videos.html', {
        'root': drive_root(), 'groups': groups, 'same': sum(1 for r in rows if r['action'] == SAME),
        'changes': len(groups[UPDATE]) + len(groups[CLEAR]), 'pending': pending_local_files(),
        # the "copy videos" button and the background copy's progress (drive_backup_views, copy_to_drive --videos-only)
        'copy': copy_state()})
