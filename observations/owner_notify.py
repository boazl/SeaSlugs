"""E-mails to the site owner about what happens on the site, addressed to settings.OWNER_NOTIFICATION_EMAIL:

* a new forum comment on an observation (forum.forum, after the message is saved) -- every comment, manager-only ones too;
* an audience rating of an observation's photo or video (ratings.rating) -- not the photographer's own stars, not a
  cleared rating, and at most one mail per rater, observation and medium every RATING_GAP (stars clicked 3, 4, 5 in a row
  send one mail);
* an observation added or changed on the site's observation form (views.edit), so the owner can check and approve it.

New sign-ups (notifications.notify_new_user_registered) and support payments (contributions.notify) keep their own
mails and settings; both fall back to OWNER_NOTIFICATION_EMAIL in settings.py.

Nothing is sent for the owner's own actions (activity.is_excluded_user), for transfers or imports, or when no address
is set. Sending runs in a background thread so a slow mail server never delays the page, and never raises: a failure
is logged and shown to managers on the /news/ page (mail_failures.py). Under the test suite's in-memory mail backend it sends at once, so tests see django.core.mail.outbox."""
import logging
import threading

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)
RATING_GAP = 10 * 60          # seconds
FOOTER = ['', 'הודעה אוטומטית מאתר SeaSlugs.org.il.']


def recipient():
    return (getattr(settings, 'OWNER_NOTIFICATION_EMAIL', '') or '').strip()


def _deliver(subject, body, to, in_thread=False):
    try:
        send_mail(subject=subject, message=body, from_email=settings.DEFAULT_FROM_EMAIL, recipient_list=[to],
                  fail_silently=False)
    except Exception as exc:
        logger.exception('Owner notification e-mail failed: %s', subject)
        from .mail_failures import record
        record(subject, to, exc, in_thread)


def send(subject, lines):
    """Sends one mail to the owner. Returns False when no address is set."""
    to = recipient()
    if not to:
        return False
    body = '\n'.join(list(lines) + FOOTER)
    if settings.EMAIL_BACKEND.endswith('locmem.EmailBackend'):
        _deliver(subject, body, to)
    else:
        threading.Thread(target=_deliver, args=(subject, body, to, True), daemon=True).start()
    return True


def _skip(user):
    from .activity import is_excluded_user
    return is_excluded_user(user)


def _who(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 'אורח (לא מחובר)'
    from .models import full_name_for
    name = full_name_for(user, 'he')
    return f'{name} ({user.username})' if name else user.username


def _label(sample):
    from .forum import observation_label
    return observation_label(sample, 'he') or f'תצפית {sample.pk}'


def _now():
    return timezone.localtime().strftime('%d/%m/%Y %H:%M')


def forum_comment(message, link):
    if _skip(message.user):
        return False
    from .notifications import forum_message_recipients
    if recipient().lower() in {u.email.strip().lower() for u in forum_message_recipients(message)}:
        return False        # the owner's address already gets this comment as a forum participant
    lines = [f'{_who(message.user)} כתב/ה תגובה חדשה בפורום על התצפית: {_label(message.observation)}']
    if message.manager_only:
        lines.append('(ההודעה מיועדת למנהל הדיון בלבד)')
    lines += ['', *([message.subject] if message.subject else []), message.text, '', f'זמן: {_now()}', f'לקריאה ולתגובה: {link}']
    return send(f'SeaSlugs · תגובה חדשה בפורום · {_label(message.observation)}', lines)


def media_rating(request, sample, media, stars, new_visitor=''):
    """After ratings.rate recorded stars (new_visitor: the guest id rate() just gave a first-time guest)."""
    from .ratings import is_photographer, rater_filter
    user = getattr(request, 'user', None)
    if not stars or _skip(user) or is_photographer(request, sample):
        return False
    who = rater_filter(request) or {'visitor': new_visitor}
    rater = f"u{who['user'].pk}" if 'user' in who else f"v{who.get('visitor', '')}"
    key = f'owner-notify-rating:{sample.pk}:{media}:{rater}'
    if not cache.add(key, 1, RATING_GAP):
        return False
    medium = 'לתמונה' if media == 'image' else 'לסרטון'
    lines = [f'{_who(user)} דירג/ה {medium} של התצפית: {_label(sample)}', '',
             f'דירוג: {stars} כוכבים ({"★" * stars}{"☆" * (5 - stars)})', f'זמן: {_now()}',
             f'לתצפית: {request.build_absolute_uri(reverse("observation-edit", args=[sample.pk]))}']
    return send(f'SeaSlugs · דירוג חדש {medium} · {_label(sample)}', lines)


def observation_saved(request, sample, created, changed=()):
    """After the observation form saved sample (created: a new observation, else an edit; changed: the labels of the
    fields that changed)."""
    user = getattr(request, 'user', None)
    if _skip(user):
        return False
    published = sample.status == sample.Status.PUBLISHED
    action = 'פורסמה תצפית חדשה' if created and published else 'נוספה תצפית חדשה' if created else 'עודכנה תצפית'
    lines = [f'{action} באתר: {_label(sample)}', f'על ידי: {_who(user)}',
             f'מצב: {"מפורסמת" if published else "ממתינה לאישור"}']
    if changed:
        lines.append('שדות ששונו: ' + ', '.join(changed))
    lines += [f'זמן: {_now()}', '',
              f'לבדיקה ולאישור: {request.build_absolute_uri(reverse("observation-edit", args=[sample.pk]))}']
    return send(f'SeaSlugs · {action} · {_label(sample)}', lines)
