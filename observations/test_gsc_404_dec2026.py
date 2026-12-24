"""Search Console's 404 report of 2026-12-24 (validation of the 14/12 fix failed): of 136 URLs, 117 already answered
301; 19 still answered 404. Five old Philippines species addresses (before "-south-china-sea") whose card still
shows the same species in the same country and sea now lead there by 301 (historical manifest, verified by an
observation's transfer UUID); the retired family Unidentiidae leads to Piseinotecidae, where the catalogue places
Unidentia. The other thirteen get no 301 (since the same day they lead for now to their genus or family page by
a 302, test_species_genus_fallback): their observations were deleted (Hypselodoris maculosa,
Dermatobranchus sp., Phyllodesmium sp., Unidentia sp. A, Nakamigawaia sp., Ercolania endophytophaga, Doto sp., and
the old Tenellia sp. -- today's "Tenellia sp." card holds a different, re-identified observation),
their species has no observation (Tenellia sp. B, Atagema sp. 12) or no row (Tritonia sp. 4, Eubranchus
mandapamensis), or the photo is not public on the live site (/observations/485/photo/, stays 404: live and Mac observation
numbers differ)."""
from django.test import SimpleTestCase, TestCase

from .models import TaxonFamily, TaxonOrder
from .species_redirects import FAMILY_REDIRECTS, HISTORICAL_SPECIES_REDIRECTS

NEW_ENTRIES = {
    'thorunna-furtiva-phillipines-indo-pacific': 'thorunna-furtiva-phillipines-indo-pacific-south-china-sea',
    'trapania-euryeia-phillipines-indo-pacific': 'trapania-euryeia-phillipines-indo-pacific-south-china-sea',
    'thuridilla-flavomaculata-phillipines-indo-pacific': 'thuridilla-flavomaculata-phillipines-indo-pacific-south-china-sea',
    'verconia-varians-phillipines-indo-pacific': 'verconia-varians-phillipines-indo-pacific-south-china-sea',
    'thuridilla-sp-7-phillipines-indo-pacific': 'thuridilla-sp-7-phillipines-indo-pacific-south-china-sea',
}
STAY_404 = ('hypselodoris-maculosa-phillipines-indo-pacific-south-china-sea', 'dermatobranchus-sp-phillipines-indo-pacific',
            'phyllodesmium-sp-phillipines-indo-pacific', 'unidentia-sp-phillipines-indo-pacific',
            'nakamigawaia-sp-phillipines-indo-pacific', 'ercolania-endophytophaga-phillipines-indo-pacific',
            'doto-sp-phillipines-indo-pacific', 'tenellia-sp-b-phillipines-indo-pacific',
            'atagema-sp-12-phillipines-indo-pacific', 'tritonia-sp-4-phillipines-indo-pacific',
            'eubranchus-mandapamensis-phillipines-indo-pacific',
            # today's "Tenellia sp." card shows another observation (re-identified 4/12), not the deleted one
            'tenellia-sp-phillipines-indo-pacific')


class ManifestEntriesTests(SimpleTestCase):
    def test_the_five_addresses_point_straight_at_todays_card(self):
        for old, current in NEW_ENTRIES.items():
            self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old][0], current, old)
            self.assertNotIn(current, HISTORICAL_SPECIES_REDIRECTS, f'{current}: no chains')

    def test_each_carries_a_transfer_uuid(self):
        for old in NEW_ENTRIES:
            self.assertEqual(len(str(HISTORICAL_SPECIES_REDIRECTS[old][1]).replace('-', '')), 32, old)

    def test_addresses_of_deleted_observations_get_no_redirect(self):
        for old in STAY_404:
            self.assertNotIn(old, HISTORICAL_SPECIES_REDIRECTS, old)


class FamilyRedirectTests(TestCase):
    def setUp(self):
        TaxonFamily.objects.create(name='Piseinotecidae', order=TaxonOrder.objects.create(name='Nudibranchia'))

    def test_unidentiidae_leads_to_piseinotecidae(self):
        self.assertEqual(FAMILY_REDIRECTS['Unidentiidae'], 'Piseinotecidae')
        response = self.client.get('/family/Unidentiidae/')
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], '/family/Piseinotecidae/')

    def test_the_language_is_kept(self):
        self.assertEqual(self.client.get('/family/Unidentiidae/?lang=en')['Location'], '/family/Piseinotecidae/?lang=en')

    def test_an_unknown_family_is_still_404(self):
        self.assertEqual(self.client.get('/family/Nosuchidae/').status_code, 404)
