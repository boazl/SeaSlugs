from django.test import SimpleTestCase

from .species_redirects import HISTORICAL_SPECIES_REDIRECTS


OLD_SUFFIX = '-phillipines-indo-pacific'
NEW_SUFFIX = '-phillipines-indo-pacific-south-china-sea'
# (2026-12-14) Search Console's 404 report: (old stem, current stem). The old address had no "-south-china-sea";
# the last nine were renamed again since, so they point straight at today's address (no chain).
PHILIPPINES_OLD_ADDRESSES = (
    ('aegires-sp-a', 'aegires-sp-a'),
    ('aegires-villosus', 'aegires-villosus'),
    ('bermudella-brunneomaculata', 'bermudella-brunneomaculata'),
    ('berthellina-delicata-pease-1861', 'berthellina-delicata-pease-1861'),
    ('bornella-anguilla', 'bornella-anguilla'),
    ('cadlinella-ornatissima', 'cadlinella-ornatissima'),
    ('chelidonura-amoena', 'chelidonura-amoena'),
    ('chromodoris-magnifica', 'chromodoris-magnifica'),
    ('chromodoris-willani', 'chromodoris-willani'),
    ('coryphellina-exoptata', 'coryphellina-exoptata'),
    ('coryphellina-flamma', 'coryphellina-flamma'),
    ('coryphellina-iurmanovi', 'coryphellina-iurmanovi'),
    ('coryphellina-sp-a', 'coryphellina-sp-a'),
    ('costasiella-kuroshimae', 'costasiella-kuroshimae'),
    ('cratena-sp', 'cratena-sp'),
    ('cyerce-basi', 'cyerce-basi'),
    ('cyerce-blackburnae', 'cyerce-blackburnae'),
    ('cyerce-nigra', 'cyerce-nigra'),
    ('dendrodoris-tuberculosa', 'dendrodoris-tuberculosa'),
    ('dermatobranchus-sp-17', 'dermatobranchus-sp-17'),
    ('discodoris-cebuensis', 'discodoris-cebuensis'),
    ('diversidoris-crocea', 'diversidoris-crocea'),
    ('elysia-cf-pusilla', 'elysia-cf-pusilla'),
    ('elysia-sp-a', 'elysia-sp-a'),
    ('ercolania-sp', 'ercolania-sp'),
    ('eubranchus-sp-17', 'eubranchus-sp-17'),
    ('eubranchus-sp-2', 'eubranchus-sp-2'),
    ('eubranchus-sp-23', 'eubranchus-sp-23'),
    ('favorinus-mirabilis', 'favorinus-mirabilis'),
    ('favorinus-sp-10', 'favorinus-sp-10'),
    ('glossodoris-rufomarginata', 'glossodoris-rufomarginata'),
    ('goniobranchus-hintuanensis', 'goniobranchus-hintuanensis'),
    ('goniobranchus-kuniei', 'goniobranchus-kuniei'),
    ('goniobranchus-sp-14', 'goniobranchus-sp-14'),
    ('goniodoridella-geminae', 'goniodoridella-geminae'),
    ('halgerda-carlsoni', 'halgerda-carlsoni'),
    ('haminoeid-sp-2', 'haminoeid-sp-2'),
    ('hexabranchus-lacer', 'hexabranchus-lacer'),
    ('hypselodoris-cerisae', 'hypselodoris-cerisae'),
    ('hypselodoris-reidi', 'hypselodoris-reidi'),
    ('hypselodoris-skyleri', 'hypselodoris-skyleri'),
    ('hypselodoris-variobranchia', 'hypselodoris-variobranchia'),
    ('lamprohaminoea-evelinae', 'lamprohaminoea-evelinae'),
    ('marioniopsis-arborescens', 'marioniopsis-arborescens'),
    ('melibe-colemani', 'melibe-colemani'),
    ('melibe-engeli', 'melibe-engeli'),
    ('mexichromis-aurora', 'mexichromis-aurora'),
    ('mexichromis-trilineata', 'mexichromis-trilineata'),
    ('miamira-sinuata', 'miamira-sinuata'),
    ('nembrotha-cristata', 'nembrotha-cristata'),
    ('nembrotha-milleri', 'nembrotha-milleri'),
    ('nembrotha-sp-5', 'nembrotha-sp-5'),
    ('okenia-sp-a', 'okenia-sp-a'),
    ('phestilla-lugubris', 'phestilla-lugubris'),
    ('phestilla-sibogae', 'phestilla-sibogae'),
    ('phyllidia-coelestis', 'phyllidia-coelestis'),
    ('phyllidia-ocellata', 'phyllidia-ocellata'),
    ('phyllidia-varicosa', 'phyllidia-varicosa'),
    ('phyllidiella-granulata', 'phyllidiella-granulata'),
    ('phyllidiopsis-fissurata', 'phyllidiopsis-fissurata'),
    ('phyllidiopsis-striata', 'phyllidiopsis-striata'),
    ('phyllodesmium-briareum', 'phyllodesmium-briareum'),
    ('phyllodesmium-crypticum', 'phyllodesmium-crypticum'),
    ('phyllodesmium-jakobsenae', 'phyllodesmium-jakobsenae'),
    ('phyllodesmium-koehleri', 'phyllodesmium-koehleri'),
    ('phyllodesmium-rudmani', 'phyllodesmium-rudmani'),
    ('plakobranchus-papua', 'plakobranchus-papua'),
    ('pleurobranchus-forskalii', 'pleurobranchus-forskalii'),
    ('sagaminopteron-nigropunctatum', 'sagaminopteron-nigropunctatum'),
    ('samla-bicolor', 'samla-bicolor'),
    ('samla-riwo', 'samla-riwo'),
    ('stiliger-cf-ornatus', 'stiliger-cf-ornatus'),
    ('tenellia-sp-18', 'tenellia-sp-18'),
    ('tenellia-sp-65', 'tenellia-sp-65'),
    ('aegires-sp-7', 'aegires-sp-12'),
    ('atagema-sp-13', 'jorunna-sp-9'),
    ('dermatobranchus-sp-6', 'armina-sp-10'),
    ('discodorid-sp', 'jorunna-sp-8'),
    ('eubranchus-sp-26', 'longibranchus-putnami'),
    ('goniodoridella-sp-8', 'murphydoris-cobbi'),
    ('haminoea-sp-5', 'liloa-sp-9'),
    ('marionia-sp-24', 'marioniopsis-sp-22'),
    ('tenellia-minor', 'phestilla-minor'),
)
# (2026-12-14) Owner's decision: old addresses whose species is now under another name -- merged rows (ocellatus-van,
# cf. strigata), the WoRMS accepted name (Marioniopsis), cf. added (Elysia), issue #38 (Thuridilla sp. 4 -> gracilis)
# and observations deleted as duplicates of another one's photo (#182 -> Mexichromis aurora, #137 -> Favorinus sp. 10).
RENAMED_SPECIES = (
    # (2026-12-28) Tenellia sp. 81 became Phestilla sp. 91 (migration 0163): its old address follows, no chain
    ('tenellia-sp-81-phillipines-indo-pacific',
     'phestilla-sp-91-phillipines-indo-pacific-south-china-sea'),
    ('plakobranchus-ocellatus-van-phillipines-indo-pacific',
     'plakobranchus-ocellatus-phillipines-indo-pacific-south-china-sea'),
    ('marionia-arborescens-phillipines-indo-pacific',
     'marioniopsis-arborescens-phillipines-indo-pacific-south-china-sea'),
    ('chromodoris-cf-strigata-phillipines-indo-pacific',
     'chromodoris-strigata-phillipines-indo-pacific-south-china-sea'),
    ('chromodoris-cf-strigata-phillipines-indo-pacific-south-china-sea',
     'chromodoris-strigata-phillipines-indo-pacific-south-china-sea'),
    ('elysia-nigropunctata-phillipines-indo-pacific',
     'elysia-cf-nigropunctata-phillipines-indo-pacific-south-china-sea'),
    ('thuridilla-sp-4-phillipines-indo-pacific',
     'thuridilla-gracilis-phillipines-indo-pacific-south-china-sea'),
    ('hypselodoris-maculosa-phillipines-indo-pacific',
     'mexichromis-aurora-phillipines-indo-pacific-south-china-sea'),
    ('tenellia-sp-a-phillipines-indo-pacific',
     'favorinus-sp-10-phillipines-indo-pacific-south-china-sea'),
)
# Old addresses with no page to point to -- left 404 (no observation left, or deleted for an unknown reason).
NOT_REDIRECTED = ('doto-sp', 'eubranchus-mandapamensis', 'nakamigawaia-sp', 'tenellia-sp', 'tenellia-sp-b',
                  'phyllodesmium-sp', 'dermatobranchus-sp', 'ercolania-endophytophaga',
                  # (2026-12-24) also left 404: test_gsc_404_dec2026
                  'unidentia-sp', 'atagema-sp-12', 'tritonia-sp-4')


class PhilippinesOldAddressRedirectTests(SimpleTestCase):
    """The Philippines species addresses published before the area got its "-south-china-sea" suffix keep working:
    each one is an exact entry of historical_species_redirects.json that sends a 301 straight to the species'
    current page (verified by the page's defining observation), never through another redirect; old addresses of
    species now under another name go to that name's page; the old addresses with no page are not redirected."""

    def test_every_old_philippines_address_redirects_to_its_current_page(self):
        self.assertEqual(len(PHILIPPINES_OLD_ADDRESSES), 83)
        for old, current in PHILIPPINES_OLD_ADDRESSES:
            with self.subTest(old=old):
                self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old + OLD_SUFFIX][0], current + NEW_SUFFIX)
                self.assertNotIn(current + NEW_SUFFIX, HISTORICAL_SPECIES_REDIRECTS)

    def test_old_addresses_of_renamed_species_redirect_to_the_current_name(self):
        self.assertEqual(len(RENAMED_SPECIES), 9)
        for old, current in RENAMED_SPECIES:
            with self.subTest(old=old):
                self.assertEqual(HISTORICAL_SPECIES_REDIRECTS[old][0], current)
                self.assertNotIn(current, HISTORICAL_SPECIES_REDIRECTS)

    def test_old_addresses_without_a_page_are_not_redirected(self):
        for stem in NOT_REDIRECTED:
            with self.subTest(stem=stem):
                self.assertNotIn(stem + OLD_SUFFIX, HISTORICAL_SPECIES_REDIRECTS)
