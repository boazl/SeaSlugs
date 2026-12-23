"""E-mails to the site owner (owner_notify.py, settings.OWNER_NOTIFICATION_EMAIL): a forum comment, an audience rating of
a photo or video, and an observation added or changed on the observation form. Not for the owner's own actions, not
without an address; ratings at most once per rater, observation and medium in RATING_GAP. The sign-up and support mails
fall back to the same address (settings.py)."""
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings

from .models import Country, DiveTrip, Profile, Region, Sample, Sea, Species

OWNER = 'owner@example.com'
BROWSER = {'HTTP_USER_AGENT': 'Mozilla/5.0 (Macintosh) Safari/605.1.15'}


@override_settings(OWNER_NOTIFICATION_EMAIL=OWNER, ACTIVITY_EXCLUDED_USERNAMES=['boazl'])
class OwnerNotifyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.boss = User.objects.create_superuser('boazl', 'b@example.com', 'pw-test-12345')
        self.photographer = User.objects.create_user('ofer', password='pw-test-12345', first_name='עופר', last_name='צלם')
        self.member = User.objects.create_user('dana', password='pw-test-12345', email='dana@example.com')
        country = Country.objects.create(name='ישראל', name_en='Israel')
        region = Region.objects.create(name='אילת', country=country, sea=Sea.objects.create(name='ים סוף'))
        self.trip = DiveTrip.objects.create(title='Eilat', year=2025, month=5, country=country, region=region, code='e1')
        self.species = Species.objects.create(scientific_name='Phyllidia ocellata')
        Species.objects.create(scientific_name='Chromodoris annae')
        self.sample = Sample(owner=self.photographer, trip=self.trip, species=self.species, video_url='https://youtu.be/aaaaaaaaaaa')
        self.sample.save_reviewed()
        mail.outbox.clear()

    def owner_mails(self):
        return [m for m in mail.outbox if m.to == [OWNER]]

    # forum
    def test_forum_comment(self):
        self.client.force_login(self.member)
        self.client.post('/forum/', {'obs': self.sample.pk, 'audience': 'manager', 'subject': 'זיהוי', 'text': 'אולי מין אחר?'})
        [sent] = self.owner_mails()
        self.assertIn('תגובה חדשה בפורום', sent.subject)
        self.assertIn('אולי מין אחר?', sent.body)
        self.assertIn('למנהל הדיון בלבד', sent.body)
        self.assertIn('dana', sent.body)

    def test_no_mail_for_the_owner_own_comment(self):
        self.client.force_login(self.boss)
        self.client.post('/forum/', {'obs': self.sample.pk, 'audience': 'all', 'text': 'שלום'})
        self.assertEqual(self.owner_mails(), [])

    def test_no_duplicate_when_the_owner_already_gets_the_forum_mail(self):
        self.photographer.email = OWNER
        self.photographer.save()
        Profile.objects.create(user=self.photographer, forum_email=True)
        self.client.force_login(self.member)
        self.client.post('/forum/', {'obs': self.sample.pk, 'audience': 'all', 'text': 'שלום'})
        self.assertEqual(len(self.owner_mails()), 1)
        self.assertIn('New forum comment', self.owner_mails()[0].subject)     # the participant mail only

    @override_settings(OWNER_NOTIFICATION_EMAIL='')
    def test_nothing_without_an_address(self):
        self.client.force_login(self.member)
        self.client.post('/forum/', {'obs': self.sample.pk, 'audience': 'all', 'text': 'שלום'})
        self.assertEqual(mail.outbox, [])

    # ratings
    def rate(self, stars, media='video'):
        return self.client.post(f'/observations/{self.sample.pk}/rating/', {'media': media, 'stars': stars}, **BROWSER)

    def test_member_rating(self):
        self.client.force_login(self.member)
        self.rate(4)
        [sent] = self.owner_mails()
        self.assertIn('דירוג חדש לסרטון', sent.subject)
        self.assertIn('4 כוכבים', sent.body)

    def test_guest_rating_and_one_mail_for_quick_changes(self):
        self.rate(3)
        self.rate(5)
        self.rate(0)
        [sent] = self.owner_mails()
        self.assertIn('אורח', sent.body)

    def test_no_mail_for_photographer_or_owner_ratings(self):
        self.client.force_login(self.photographer)
        self.rate(5)
        self.client.force_login(self.boss)
        self.rate(5)
        self.assertEqual(self.owner_mails(), [])

    # observations
    def form(self, **extra):
        return dict({'species': 'Chromodoris annae', 'trip': str(self.trip.pk), 'site': '', 'kind': 'species',
                     'video_url': 'https://youtu.be/bbbbbbbbbbb'}, **extra)

    def test_new_observation(self):
        self.client.force_login(self.member)
        self.client.post('/observations/new/', self.form())
        new = Sample.objects.exclude(pk=self.sample.pk).get()
        [sent] = self.owner_mails()
        self.assertIn('תצפית חדשה', sent.subject)
        self.assertIn('Chromodoris annae', sent.body)
        self.assertIn(f'/observations/{new.pk}/edit/', sent.body)

    def test_changed_observation_lists_changed_fields(self):
        self.client.force_login(self.photographer)
        self.client.post(f'/observations/{self.sample.pk}/edit/',
                         self.form(species='Phyllidia ocellata', video_url='https://youtu.be/ccccccccccc'))
        [sent] = self.owner_mails()
        self.assertIn('עודכנה תצפית', sent.subject)
        self.assertIn('שדות ששונו', sent.body)

    def test_no_mail_for_the_owner_own_observation(self):
        self.client.force_login(self.boss)
        self.client.post('/observations/new/', self.form())
        self.assertEqual(self.owner_mails(), [])


@override_settings(OWNER_NOTIFICATION_EMAIL=OWNER, NEW_USER_NOTIFICATION_EMAIL=OWNER, ACTIVITY_EXCLUDED_USERNAMES=['boazl'])
class MailFailureTests(TestCase):
    """A mail that fails is recorded (ActivityEvent mail_failed, not public) and listed for managers on /news/."""

    def setUp(self):
        cache.clear()
        self.boss = User.objects.create_superuser('boazl', 'b@example.com', 'pw-test-12345')

    def failing(self):
        from unittest.mock import patch
        return patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('Connection unexpectedly closed'))

    def test_owner_mail_failure_is_recorded_and_shown_to_managers(self):
        from .models import ActivityEvent
        from .owner_notify import send
        with self.failing():
            send('SeaSlugs · בדיקה', ['שורה'])
        event = ActivityEvent.objects.get(kind='mail_failed')
        self.assertFalse(event.public)
        self.assertEqual(event.detail['to'], OWNER)
        self.client.force_login(self.boss)
        html = self.client.get('/news/').content.decode()
        self.assertIn('מיילים שלא נשלחו', html)
        self.assertIn('SeaSlugs · בדיקה', html)
        self.assertIn('Connection unexpectedly closed', html)

    def test_signup_mail_failure_is_recorded_not_shown_publicly(self):
        from .models import ActivityEvent
        with self.failing():
            self.client.post('/observations/signup/', dict(username='fresh', email='f@example.com', first_name='F', last_name='D',
                             password1='really-unusual-password-731', password2='really-unusual-password-731'))
        self.assertTrue(ActivityEvent.objects.filter(kind='mail_failed', name='SeaSlugs - New user registration').exists())
        self.client.logout()
        self.assertNotIn('מיילים שלא נשלחו', self.client.get('/news/').content.decode())

    def test_no_box_without_failures(self):
        self.client.force_login(self.boss)
        self.assertNotIn('id="mail-failures"', self.client.get('/news/').content.decode())
