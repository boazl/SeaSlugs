"""A species address with no page (no live card, no 301 in the manifest or recorded) leads for now to its genus page
by a temporary 302 -- the slug's first word is the genus -- or, when the genus has no page, to its family page;
?lang= is kept; nowhere to go -> 404. As soon as a card is live at the address again, the species page answers
(owner's decision, 2026-12-24, for Search Console's remaining 404s)."""
from django.test import TestCase

from .models import TaxonFamily, TaxonGenus
from .species_redirects import taxon_fallback_target
from .test_seo import SeoFixture


class GenusFallbackTests(SeoFixture):
    def test_a_missing_species_of_a_live_genus_goes_to_the_genus_page(self):
        response = self.client.get('/species/chromodoris-sp-z-phillipines-indo-pacific/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/genus/Chromodoris/')
        self.assertEqual(response['Cache-Control'], 'no-cache')

    def test_the_language_is_kept(self):
        response = self.client.get('/species/chromodoris-sp-z-phillipines-indo-pacific/?lang=en')
        self.assertEqual(response['Location'], '/genus/Chromodoris/?lang=en')

    def test_a_genus_without_a_page_falls_back_to_its_family(self):
        TaxonGenus.objects.create(name='Doriprismatica', family=self.family)
        self.assertEqual(taxon_fallback_target('doriprismatica-sp-phillipines-indo-pacific'),
                         f'/family/{self.family.name}/')

    def test_nowhere_to_go_is_still_404(self):
        lonely = TaxonFamily.objects.create(name='Dotidae', order=self.order)
        TaxonGenus.objects.create(name='Doto', family=lonely)
        self.assertEqual(self.client.get('/species/doto-sp-phillipines-indo-pacific/').status_code, 404)
        self.assertEqual(self.client.get('/species/no-such-genus-at-all/').status_code, 404)
        self.assertEqual(self.client.get('/species/2026-numbers-first/').status_code, 404)

    def test_a_live_card_answers_itself(self):
        self.assertEqual(self.client.get(f'/species/{self.area.slug}/').status_code, 200)
