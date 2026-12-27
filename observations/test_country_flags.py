"""Visitor-country flags on the news page show on Windows too: Windows has no flag emoji and shows two letters
("IL"), so the page loads a font holding only the flags (Twemoji Country Flags, CC-BY 4.0, served from the site's
static files with its license note), limited by unicode-range to the flag characters, and the script puts each flag
in its own .country-flag span that uses that font (the country name keeps the page font)."""
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from .models import DailyVisitor

FONT_DIR = Path(settings.BASE_DIR) / 'observations' / 'static' / 'observations' / 'fonts'


class CountryFlagFontTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        DailyVisitor.objects.create(day=timezone.localdate(), key='k', country='IL', views=1)
        self.client.force_login(User.objects.create_superuser('boss', password='pw-test-12345'))

    def test_the_font_and_its_license_note_are_in_the_static_files(self):
        font = FONT_DIR / 'TwemojiCountryFlags.woff2'
        self.assertTrue(font.exists())
        self.assertEqual(font.read_bytes()[:4], b'wOF2')
        self.assertIn('CC-BY 4.0', (FONT_DIR / 'TwemojiCountryFlags-LICENSE.txt').read_text())

    def test_the_news_page_declares_the_flag_font_for_flag_characters_only(self):
        html = self.client.get('/news/').content.decode()
        self.assertIn('@font-face{font-family:"Twemoji Country Flags";unicode-range:U+1F1E6-1F1FF', html)
        self.assertIn('/static/observations/fonts/TwemojiCountryFlags.woff2', html)
        self.assertIn('.country-flag{font-family:"Twemoji Country Flags"', html)

    def test_the_script_puts_each_flag_in_its_own_span(self):
        html = self.client.get('/news/').content.decode()
        self.assertIn('data-country="IL"', html)
        self.assertIn("f.className='country-flag'", html)
