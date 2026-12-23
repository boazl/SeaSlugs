"""A site e-mail that could not be sent is recorded in the activity log (ActivityEvent kind mail_failed, never public)
and shown to managers on the /news/ page (news.manager_data), with its time, subject, recipient and the error. Every
sender records its failures here: owner_notify, notifications (sign-up and forum mails) and contributions.notify."""
import logging

from django.db import connection

logger = logging.getLogger(__name__)
RECENT_DAYS = 30


def record(subject, recipient, error, in_thread=False):
    """Never raises: a failure to record is only logged."""
    from .models import ActivityEvent
    try:
        ActivityEvent.objects.create(kind=ActivityEvent.Kind.MAIL_FAILED, public=False, name=(subject or '')[:300],
                                     detail={'to': recipient or '', 'error': f'{type(error).__name__}: {error}'[:500]})
    except Exception:
        logger.exception('Could not record a failed e-mail: %s', subject)
    finally:
        if in_thread:
            connection.close()       # a mail thread's own database connection


def recent(limit=50):
    from datetime import timedelta
    from django.utils import timezone
    from .models import ActivityEvent
    since = timezone.now() - timedelta(days=RECENT_DAYS)
    return [{'when': timezone.localtime(e.created_at), 'subject': e.name, 'to': e.detail.get('to', ''),
             'error': e.detail.get('error', '')}
            for e in ActivityEvent.objects.filter(kind=ActivityEvent.Kind.MAIL_FAILED, created_at__gte=since)[:limit]]
