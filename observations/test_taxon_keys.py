"""Keys and the sea-slug tree on the taxon pages, and the order/family texts of 2026-12.

Rules:
  * An order's own page shows its key to families; a sub-order's or superfamily's page shows none.
  * A family page shows its key to genera when the family has more than one genus.
  * Every order's own page shows the panel of all orders; a card links (and reacts to the pointer) only when its
    order has a gallery page, and the current order is marked, not linked.
  * The Nudibranchia page also shows the tree: Doridina and Cladobranchia with their superfamilies.
  * A taxon name in a key or the tree links to its page only when that page exists; otherwise it is plain text.
  * Every page shows one language: Hebrew by default, English with ?lang=en.
  * The data file is consistent: every jump goes to a couplet of the same key, and no taxon ends two leads.
  * Migration 0154 renames Acochlidiacea -> Acochlidiimorpha and Rhodopemorpha -> Mesoneura (rows, species,
    observations), sets the approved Hebrew names and fills texts only where they are still blank.
"""
import io
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .models import Country, DiveTrip, Region, Sample, Sea, Species, TaxonFamily, TaxonGenus, TaxonOrder
from .taxon_keys import data


def png(color):
    buffer = io.BytesIO()
    Image.new('RGB', (40, 30), color).save(buffer, 'PNG')
    return SimpleUploadedFile('p.png', buffer.getvalue(), content_type='image/png')


class TaxonKeyDataTests(TestCase):
    """The data file: jumps stay inside their key, and every taxon is reached by one lead only."""

    def check(self, couplets, label):
        numbers = {c[0] for c in couplets}
        seen = []
        for c in couplets:
            for target in (c[3], c[6]):
                if isinstance(target, int):
                    self.assertIn(target, numbers, f'{label}: jump to missing couplet {target}')
                else:
                    seen += [n.strip() for n in target.split('·') if n.strip()]
        self.assertEqual(len(seen), len(set(seen)), f'{label}: a taxon ends more than one lead')

    def test_family_keys(self):
        for key in data()['keys']:
            self.check(key['c'], key['k'])

    def test_genus_keys(self):
        for family, key in data()['gkeys'].items():
            self.check(key['c'], family)

    def test_every_order_in_the_tree_has_an_icon(self):
        icons = data()['icons']
        for o in data()['orders']:
            self.assertIn(o['k'], icons)


class TaxonKeyPageTests(TestCase):
    def setUp(self):
        owner = User.objects.create_superuser('manager', password='test-password')
        country = Country.objects.create(name='ישראל', name_en='Israel')
        sea = Sea.objects.create(name='ים סוף', name_en='Red Sea')
        region = Region.objects.create(name='אילת', name_en='Eilat', country=country, sea=sea)
        trip = DiveTrip.objects.create(title='Trip', year=2026, country=country, region=region)
        self.nudi = TaxonOrder.objects.create(name='Nudibranchia', name_he='חשופיות')
        self.doridina = TaxonOrder.objects.create(name='Nudibranchia', sub_order='Doridina', name_he='חשופיות זר')
        self.chromo = TaxonOrder.objects.create(name='Nudibranchia', sub_order='Doridina', superfamily='Chromodoridoidea')
        self.saco = TaxonOrder.objects.create(name='Sacoglossa', name_he='עלעליות')
        chromodorids = TaxonFamily.objects.create(name='Chromodorididae', order=self.nudi, superfamily='Chromodoridoidea')
        TaxonFamily.objects.create(name='Polyceridae', order=self.nudi, superfamily='Polyceroidea')
        plako = TaxonFamily.objects.create(name='Plakobranchidae', order=self.saco)
        TaxonGenus.objects.create(name='Chromodoris', family=chromodorids)
        TaxonGenus.objects.create(name='Plakobranchus', family=plako)
        TaxonGenus.objects.create(name='Elysia', family=plako)
        for i, (genus, sp) in enumerate([('Chromodoris', 'annae'), ('Plakobranchus', 'ocellatus')]):
            species = Species.objects.create(scientific_name=f'{genus} {sp}', genus=genus, species=sp)
            Sample(owner=owner, trip=trip, species=species, image=png((i * 70, 40, 90))).save_reviewed()

    def html(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_an_order_page_shows_its_key_to_families(self):
        html = self.html(reverse('order-page', args=[self.nudi.pk]))
        self.assertIn('מגדיר למשפחות', html)
        self.assertIn(f'href="{reverse("family-page", args=["Chromodorididae"])}"', html)   # has a gallery page
        self.assertNotIn(f'href="{reverse("family-page", args=["Polyceridae"])}"', html)    # no page: plain text
        self.assertIn('>Polyceridae<', html)

    def test_the_nudibranchia_page_shows_the_tree(self):
        html = self.html(reverse('order-page', args=[self.nudi.pk]))
        self.assertIn('class="taxon-tree"', html)
        self.assertIn('Doridina', html)
        self.assertIn('Cladobranchia', html)
        self.assertIn(f'href="{reverse("order-page", args=[self.saco.pk])}"', html)   # another order with a page
        self.assertIn(f'href="{reverse("order-page", args=[self.chromo.pk])}"', html)

    def test_other_orders_have_no_tree(self):
        html = self.html(reverse('order-page', args=[self.saco.pk]))
        self.assertFalse('class="taxon-tree"' in html)

    def test_every_order_page_shows_the_orders_panel(self):
        TaxonOrder.objects.create(name='Pteropoda', name_he='חינניות המצולה')     # no gallery species: no page
        html = self.html(reverse('order-page', args=[self.saco.pk]))
        self.assertIn('class="species-section taxon-orders"', html)
        self.assertIn(f'class="tree-order is-link" href="{reverse("order-page", args=[self.nudi.pk])}"', html)
        self.assertIn('aria-current="page"', html)                                   # Sacoglossa, marked
        self.assertNotIn(f'href="{reverse("order-page", args=[self.saco.pk])}"', html.split('taxon-orders')[1].split('</section>')[0])
        pteropoda = TaxonOrder.objects.get(name='Pteropoda')
        self.assertNotIn(f'href="{reverse("order-page", args=[pteropoda.pk])}"', html)
        self.assertIn('חינניות המצולה', html)
        self.assertIn('מגדיר למשפחות', html)

    def test_a_superfamily_page_has_no_key(self):
        html = self.html(reverse('order-page', args=[self.chromo.pk]))
        self.assertFalse('class="key-couplets"' in html)

    def test_a_family_page_shows_its_key_to_genera(self):
        html = self.html(reverse('family-page', args=['Plakobranchidae']))
        self.assertIn('מגדיר לסוגים', html)
        self.assertIn(f'href="{reverse("genus-page", args=["Plakobranchus"])}"', html)
        self.assertNotIn(f'href="{reverse("genus-page", args=["Elysia"])}"', html)

    def test_english_page(self):
        html = self.html(reverse('family-page', args=['Plakobranchidae']) + '?lang=en')
        self.assertIn('Key to genera', html)
        self.assertNotIn('מגדיר לסוגים', html)
        self.assertIn('→', html)
        self.assertIn(reverse('genus-page', args=['Plakobranchus']) + '?lang=en', html)


class OrderFamilyTextsMigrationTests(TestCase):
    """Migration 0154 run again on rows created after the test database was built."""

    def run_migration(self):
        import_module('observations.migrations.0154_order_family_texts').run(apps, None)

    def test_renames_follow_worms(self):
        TaxonOrder.objects.create(name='Acochlidiacea')
        TaxonOrder.objects.create(name='Rhodopemorpha')
        Species.objects.create(scientific_name='Pseudunela cornuta', genus='Pseudunela', species='cornuta', order='Acochlidiacea')
        self.run_migration()
        self.assertTrue(TaxonOrder.objects.filter(name='Acochlidiimorpha').exists())
        self.assertTrue(TaxonOrder.objects.filter(name='Mesoneura').exists())
        self.assertFalse(TaxonOrder.objects.filter(name__in=['Acochlidiacea', 'Rhodopemorpha']).exists())
        self.assertEqual(Species.objects.get(genus='Pseudunela').order, 'Acochlidiimorpha')

    def test_hebrew_names_and_texts(self):
        TaxonOrder.objects.create(name='Pteropoda', name_he='פרפרי ים')
        TaxonOrder.objects.create(name='Aplysiida', superfamily='Akeroidea', name_he='מגן ראש – אקרואידאה')
        TaxonOrder.objects.create(name='Nudibranchia', description_he='קיים')
        TaxonOrder.objects.create(name='Nudibranchia', sub_order='Doridina', description_he='Nu')
        TaxonFamily.objects.create(name='Juliidae')
        self.run_migration()
        self.assertEqual(TaxonOrder.objects.get(name='Pteropoda').name_he, 'חינניות המצולה – פרפרי ים ומלאכי ים')
        self.assertEqual(TaxonOrder.objects.get(superfamily='Akeroidea').name_he, 'ארנבי ים – מגן ראש')
        base = TaxonOrder.objects.get(name='Nudibranchia', sub_order='')
        self.assertEqual(base.description_he, 'קיים')                     # typed text is never overwritten
        self.assertTrue(base.description_en)                               # a blank field is filled
        self.assertEqual(TaxonOrder.objects.get(sub_order='Doridina').description_he, '')
        self.assertIn('Caulerpa', TaxonFamily.objects.get(name='Juliidae').description_en)
