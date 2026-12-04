import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

TEMPLATES = Path(settings.BASE_DIR) / 'observations' / 'templates' / 'observations'


class LatinNameCardDirectionTests(SimpleTestCase):
    """A species card's Latin name is set left-to-right in both languages: in the Hebrew view a card h3 that has
    both the "hebrew" class and dir="ltr" (genus, taxon and trip pages) must not take the class's direction:rtl,
    or the final dot of an undescribed name ("Tenellia sp.") shows before the genus (".Tenellia sp")."""

    def setUp(self):
        self.css = (Path(settings.BASE_DIR) / 'dist' / 'styles.css').read_text(encoding='utf-8')

    def test_css_keeps_ltr_cards_ltr(self):
        rule = re.search(r'\.card h3\.hebrew\[dir="ltr"\]\{([^}]*)\}', self.css)
        self.assertIsNotNone(rule)
        self.assertIn('direction:ltr', rule.group(1))

    def test_ltr_rule_comes_after_the_rtl_rule(self):
        self.assertGreater(self.css.index('.card h3.hebrew[dir="ltr"]'), self.css.index('.card h3.hebrew{'))

    def test_card_templates_mark_latin_names_ltr(self):
        for name in ('_genus_species_card.html', 'taxon_page.html'):
            html = (TEMPLATES / name).read_text(encoding='utf-8')
            self.assertIn('<h3 class="hebrew" dir="ltr">{{ area.display_name|name_html }}', html, name)
