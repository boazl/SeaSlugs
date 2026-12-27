"""Sample taxonomy: order / family / genus / species fields that depend on the sample's kind,
the open-nomenclature qualifier and life stage, the full name, the image file name, the form,
the transfer format (old rows still accepted) and migration 0041."""
import json
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from .forms import SampleForm
from .models import Country, Sea, Region, DiveTrip, Species, Sample, TaxonOrder, TaxonFamily, TaxonGenus
from .table_transfer import TABLES, export_table, plan


class TaxonomyBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('owner', password='a-valid-password-927')
        self.country = Country.objects.create(name='Israel'); self.sea = Sea.objects.create(name='Med')
        self.region = Region.objects.create(name='Akhziv', country=self.country, sea=self.sea)
        self.trip = DiveTrip.objects.create(title='t', code='ak24', year=2024, country=self.country, region=self.region)
        self.order = TaxonOrder.objects.create(name='Nudibranchia')
        self.other_order = TaxonOrder.objects.create(name='Cephalaspidea')
        self.family = TaxonFamily.objects.create(name='Chromodorididae', order=self.order)
        self.other_family = TaxonFamily.objects.create(name='Aglajidae', order=self.other_order)
        self.genus = TaxonGenus.objects.create(name='Chromodoris', family=self.family)
        self.other_genus = TaxonGenus.objects.create(name='Chelidonura', family=self.other_family)
        self.species = Species.objects.create(genus='Chromodoris', species='strigata', author='Rudman, 1982')
        self._n = 0
    def sample(self, **kw):
        self._n += 1
        kw.setdefault('video_url', f'https://youtu.be/{str(self._n).zfill(11)}')
        return Sample(owner=self.user, trip=self.trip, **kw)


class KindFieldsTests(TaxonomyBase):
    def test_order_kind_keeps_only_the_order(self):
        s = self.sample(kind=Sample.Kind.ORDER, order='Nudibranchia', family='Chromodorididae', genus='Chromodoris',
                        species=self.species, species_other='x', identification_qualifier='cf.')
        s.full_clean(); s.save()
        s.refresh_from_db()
        self.assertEqual((s.order, s.family, s.genus, s.species_id, s.species_other, s.identification_qualifier), ('Nudibranchia', '', '', None, '', ''))

    def test_family_kind_fills_its_order_and_clears_genus_and_species(self):
        s = self.sample(kind=Sample.Kind.FAMILY, family='Chromodorididae', genus='Chromodoris', species=self.species)
        s.full_clean(); s.save(); s.refresh_from_db()
        self.assertEqual((s.order, s.family, s.genus, s.species_id), ('Nudibranchia', 'Chromodorididae', '', None))

    def test_genus_kind_fills_family_and_order_from_the_tables(self):
        s = self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris')
        s.full_clean(); s.save(); s.refresh_from_db()
        self.assertEqual((s.order, s.family, s.genus, s.species_id), ('Nudibranchia', 'Chromodorididae', 'Chromodoris', None))

    def test_species_kind_takes_genus_family_and_order_from_the_species_and_tables(self):
        s = self.sample(species=self.species, order='Wrong', genus='Wrong')
        s.full_clean(); s.save(); s.refresh_from_db()
        self.assertEqual((s.order, s.family, s.genus), ('Nudibranchia', 'Chromodorididae', 'Chromodoris'))

    def test_species_outside_the_tables_falls_back_to_its_own_family_and_order(self):
        sp = Species.objects.create(genus='Newgenus', species='novus', family='Newfamily', order='Neworder')
        s = self.sample(species=sp); s.full_clean()
        self.assertEqual((s.order, s.family, s.genus), ('Neworder', 'Newfamily', 'Newgenus'))

    def test_plain_save_without_clean_also_normalises(self):
        # transfers and scripts save without full_clean(): the stored row must still be consistent
        s = self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris', species_other='stale', species=self.species)
        s.save(); s.refresh_from_db()
        self.assertEqual((s.order, s.family, s.genus, s.species_id, s.species_other), ('Nudibranchia', 'Chromodorididae', 'Chromodoris', None, ''))
        sp = self.sample(species=self.species); sp.save(); sp.refresh_from_db()
        self.assertEqual((sp.order, sp.family, sp.genus), ('Nudibranchia', 'Chromodorididae', 'Chromodoris'))

    def test_collection_kind_clears_the_taxonomy_fields(self):
        s = self.sample(kind=Sample.Kind.COLLECTION, title='Night dive', order='Nudibranchia', family='x', genus='y',
                        life_stage='juv.')
        s.full_clean()
        self.assertEqual((s.order, s.family, s.genus, s.life_stage), ('', '', '', ''))

    def test_each_kind_requires_its_own_field(self):
        for kind, field in ((Sample.Kind.ORDER, 'order'), (Sample.Kind.FAMILY, 'family'), (Sample.Kind.GENUS, 'genus'), (Sample.Kind.SPECIES, 'species')):
            with self.assertRaises(ValidationError) as ctx:
                self.sample(kind=kind).full_clean()
            self.assertIn(field, ctx.exception.message_dict, kind)
        # a genus name in the wrong field does not satisfy a FAMILY sample
        with self.assertRaises(ValidationError) as ctx:
            self.sample(kind=Sample.Kind.FAMILY, genus='Chromodoris').full_clean()
        self.assertIn('family', ctx.exception.message_dict)

    def test_conflicting_levels_are_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris', family='Aglajidae').full_clean()
        self.assertIn('family', ctx.exception.message_dict)
        with self.assertRaises(ValidationError) as ctx:
            self.sample(kind=Sample.Kind.FAMILY, family='Chromodorididae', order='Cephalaspidea').full_clean()
        self.assertIn('order', ctx.exception.message_dict)

    def test_unknown_names_are_accepted_as_typed(self):
        s = self.sample(kind=Sample.Kind.GENUS, genus='Brandnewgenus'); s.full_clean()
        self.assertEqual((s.genus, s.family, s.order), ('Brandnewgenus', '', ''))

    def test_species_other_is_only_for_species_kind_and_not_with_a_species(self):
        with self.assertRaises(ValidationError) as ctx:
            self.sample(species=self.species, species_other='x').full_clean()
        self.assertIn('species_other', ctx.exception.message_dict)
        s = self.sample(species=None, species_other='Chromodoris sp. new'); s.full_clean()
        self.assertEqual(s.species_other, 'Chromodoris sp. new')
        self.assertTrue(s.publication_reasons())

    def test_genus_kind_samples_publish_without_an_other_warning(self):
        s = self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris')
        s.save_reviewed(actor=self.user, approve=True)
        self.assertEqual(s.status, 'published')
        self.assertFalse(any('להחליף את ערך המין' in r for r in s.publication_reasons()))

    def test_a_genus_sample_is_what_its_genus_shows(self):
        # the genus' own observation is shown first; its defining sample is one of its species
        from .defining import display_sample
        s = self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris')
        s.save_reviewed(actor=self.user, approve=True)
        self.genus.refresh_from_db()
        self.assertEqual(display_sample(self.genus), s)
        self.assertNotEqual(self.genus.defining_sample_id, s.pk)


class NameTests(TaxonomyBase):
    def test_name_comes_from_the_field_that_matches_the_kind(self):
        self.assertEqual(self.sample(kind=Sample.Kind.ORDER, order='Nudibranchia').taxon_name, 'Nudibranchia')
        self.assertEqual(self.sample(kind=Sample.Kind.FAMILY, family='Chromodorididae').taxon_name, 'Chromodorididae')
        self.assertEqual(self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris').taxon_name, 'Chromodoris')
        self.assertEqual(self.sample(species=self.species).taxon_name, 'Chromodoris strigata')
        self.assertEqual(self.sample(kind=Sample.Kind.COLLECTION, title='Trip').taxon_name, 'Trip')

    def test_full_name_has_qualifier_author_and_life_stage(self):
        s = self.sample(species=self.species)
        self.assertEqual(s.taxon_full_name, 'Chromodoris strigata Rudman, 1982')
        s.identification_qualifier = 'cf.'; s.life_stage = 'juv.'
        self.assertEqual(s.taxon_full_name, 'Chromodoris cf. strigata Rudman, 1982 juv.')
        self.assertEqual(s.taxon_label, 'Chromodoris cf. strigata juv.')
        s.identification_qualifier = 'aff.'
        self.assertEqual(s.taxon_label, 'Chromodoris aff. strigata juv.')

    def test_image_name_ignores_the_qualifier_and_uses_the_kind_field(self):
        s = self.sample(species=self.species, identification_qualifier='cf.')
        self.assertEqual(s.canonical_image_name(), 'observations/ak24-chromodoris-strigata.jpg')
        g = self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris', family='Chromodorididae')
        self.assertEqual(g.canonical_image_name(), 'observations/genera-chromodoris.jpg')
        f = self.sample(kind=Sample.Kind.FAMILY, family='Chromodorididae', genus='Chromodoris')
        f.sync_taxonomy()
        self.assertEqual(f.canonical_image_name(), 'observations/families-chromodorididae.jpg')


class FormTests(TaxonomyBase):
    def data(self, **kw):
        d = dict(kind='species', title='', order='', family='', genus='', species='', identification_qualifier='', life_stage='',
                 species_other='', trip=str(self.trip.pk), site='', site_other='', day='', depth='', video_url='https://youtu.be/abcdefghijk')
        d.update(kw); return d
    def test_genus_sample_is_saved_from_the_genus_field(self):
        form = SampleForm(self.data(kind='genus', genus='Chromodoris', species='stale text'))
        self.assertTrue(form.is_valid(), form.errors)
        s = form.save(commit=False); s.owner = self.user; s.save()
        self.assertEqual((s.kind, s.genus, s.family, s.order, s.species_id, s.species_other),
                         ('genus', 'Chromodoris', 'Chromodorididae', 'Nudibranchia', None, ''))
    def test_species_sample_with_qualifier_and_life_stage(self):
        form = SampleForm(self.data(species='Chromodoris strigata', identification_qualifier='cf.', life_stage='juv.'))
        self.assertTrue(form.is_valid(), form.errors)
        s = form.save(commit=False); s.owner = self.user; s.save()
        self.assertEqual((s.species_id, s.identification_qualifier, s.life_stage, s.genus), (self.species.pk, 'cf.', 'juv.', 'Chromodoris'))
    def test_missing_taxon_for_the_kind_is_a_form_error(self):
        form = SampleForm(self.data(kind='family'))
        self.assertFalse(form.is_valid()); self.assertIn('family', form.errors)
    def test_invalid_qualifier_is_rejected(self):
        form = SampleForm(self.data(species='Chromodoris strigata', identification_qualifier='sp.'))
        self.assertFalse(form.is_valid()); self.assertIn('identification_qualifier', form.errors)
    def test_full_name_is_read_only_and_shown_on_edit(self):
        s = self.sample(species=self.species, identification_qualifier='cf.'); s.save()
        form = SampleForm(instance=s)
        self.assertTrue(form.fields['full_name'].disabled)
        self.assertEqual(form.initial['full_name'], 'Chromodoris cf. strigata Rudman, 1982')
        # a posted value for it is ignored
        form = SampleForm(self.data(species='Chromodoris strigata', full_name='tampered'))
        self.assertTrue(form.is_valid(), form.errors); self.assertNotIn('tampered', str(form.cleaned_data.values()))
    def test_page_ships_the_cascade_data(self):
        self.client.force_login(self.user)
        response = self.client.get('/observations/new/')
        self.assertContains(response, 'name="order"'); self.assertContains(response, 'name="family"'); self.assertContains(response, 'name="genus"')
        self.assertContains(response, 'name="identification_qualifier"'); self.assertContains(response, 'name="life_stage"')
        self.assertContains(response, 'id="order-options"')
        taxonomy = response.context['taxonomy']
        self.assertIn('Nudibranchia', taxonomy['orders'])
        self.assertIn(('Chromodoris', 'Chromodorididae', 'Nudibranchia'), taxonomy['genera'])
        self.assertIn(('Chromodorididae', 'Nudibranchia'), taxonomy['families'])
        self.assertEqual(taxonomy['authors']['Chromodoris strigata'], 'Rudman, 1982')


class ListingTests(TaxonomyBase):
    def test_listing_heading_shows_the_qualifier(self):
        self.client.force_login(self.user)
        s = self.sample(species=self.species, identification_qualifier='cf.'); s.save_reviewed(actor=self.user, approve=True)
        response = self.client.get('/observations/')
        self.assertContains(response, '<h2><i>Chromodoris</i> cf. <i>strigata</i></h2>')   # italic names, roman qualifier
    def test_order_family_genus_filters_use_the_sample_fields(self):
        self.client.force_login(self.user)
        sp = self.sample(species=self.species); sp.save_reviewed(actor=self.user, approve=True)
        fam = self.sample(kind=Sample.Kind.FAMILY, family='Aglajidae'); fam.save_reviewed(actor=self.user, approve=True)
        response = self.client.get('/observations/?order=Cephalaspidea')
        self.assertEqual([i.pk for i in response.context['observations']], [fam.pk])
        response = self.client.get('/observations/?genus=Chromodoris')
        self.assertEqual([i.pk for i in response.context['observations']], [sp.pk])
        self.assertIn('Aglajidae', response.context['families'])


class TransferTests(TaxonomyBase):
    def export(self):
        s = self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris'); s.save_reviewed(actor=self.user, approve=True)
        return s, export_table('samples')
    def test_new_fields_are_exported_and_roundtrip(self):
        s, doc = self.export()
        row = doc['rows'][0]
        self.assertEqual((row['order'], row['family'], row['genus'], row['identification_qualifier'], row['life_stage']),
                         ('Nudibranchia', 'Chromodorididae', 'Chromodoris', '', ''))
        self.assertEqual(plan(json.loads(json.dumps(doc)))[0]['action'], 'same')
    def test_rows_from_before_the_taxonomy_fields_are_still_accepted(self):
        s, doc = self.export()
        old = {k: v for k, v in doc['rows'][0].items() if k not in ('order', 'family', 'genus', 'identification_qualifier', 'life_stage')}
        old['species_other'] = 'Chromodoris'     # how a genus-kind sample used to carry its name
        doc['rows'] = [old]
        result = plan(doc)[0]
        self.assertEqual(result['action'], 'same')
        self.assertEqual((result['object'].genus, result['object'].species_other), ('Chromodoris', ''))
    def test_oldest_rows_without_transfer_id_and_image_are_still_accepted(self):
        s, doc = self.export()
        skip = ('order', 'family', 'genus', 'identification_qualifier', 'life_stage', 'transfer_id', 'image')
        old = {k: v for k, v in doc['rows'][0].items() if k not in skip}
        old['species_other'] = 'Chromodoris'
        doc['rows'] = [old]
        self.assertEqual(plan(doc)[0]['object'].genus, 'Chromodoris')
    def test_a_row_with_unknown_extra_fields_is_still_rejected(self):
        s, doc = self.export()
        doc['rows'][0]['bogus'] = 'x'
        with self.assertRaises(ValidationError): plan(doc)


class Migration0041Tests(TransactionTestCase):
    before = [('observations', '0040_sample_taxonomy_fields')]
    after = [('observations', '0041_sample_taxonomy_data')]
    prior = [('observations', '0039_species_scientific_name_not_editable')]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_taxon_names_move_out_of_species_other_and_back(self):
        old = self.migrate(self.before)
        g = lambda n: old.get_model('observations', n)
        owner = old.get_model('auth', 'User').objects.create(username='o')
        trip = g('DiveTrip').objects.create(title='t')
        order = g('TaxonOrder').objects.create(name='Nudibranchia')
        family = g('TaxonFamily').objects.create(name='Chromodorididae', order=order)
        g('TaxonGenus').objects.create(name='Chromodoris', family=family)
        sp = g('Species').objects.create(scientific_name='Chromodoris annae', genus='Chromodoris', species='annae', order='Doridida')
        mk = lambda **kw: g('Sample').objects.create(owner=owner, trip=trip, video_url='https://youtu.be/x', **kw)
        genus = mk(kind='genus', species_other='Chromodoris')
        fam = mk(kind='family', species_other='Chromodorididae')
        order_s = mk(kind='order', species_other='Nudibranchia')
        species = mk(kind='species', species=sp)
        other = mk(kind='species', species_other='Undescribed')
        coll = mk(kind='collection', title='c')

        new = self.migrate(self.after)
        S = new.get_model('observations', 'Sample')
        f = lambda s: S.objects.values_list('order', 'family', 'genus', 'species_other', 'species_id').get(pk=s.pk)
        self.assertEqual(f(genus), ('Nudibranchia', 'Chromodorididae', 'Chromodoris', '', None))
        self.assertEqual(f(fam), ('Nudibranchia', 'Chromodorididae', '', '', None))
        self.assertEqual(f(order_s), ('Nudibranchia', '', '', '', None))
        self.assertEqual(f(species), ('Nudibranchia', 'Chromodorididae', 'Chromodoris', '', sp.pk))   # via the genus, not species.order
        self.assertEqual(f(other), ('', '', '', 'Undescribed', None))
        self.assertEqual(f(coll), ('', '', '', '', None))

        back = self.migrate(self.before)
        Sb = back.get_model('observations', 'Sample')
        self.assertEqual(Sb.objects.get(pk=genus.pk).species_other, 'Chromodoris')
        self.assertEqual(Sb.objects.get(pk=fam.pk).species_other, 'Chromodorididae')
        self.assertEqual(Sb.objects.get(pk=order_s.pk).species_other, 'Nudibranchia')
        self.assertEqual(Sb.objects.get(pk=other.pk).species_other, 'Undescribed')


class EpithetFieldTests(TaxonomyBase):
    """The species field of a sample holds the epithet only; the genus has its own field."""
    def data(self, **kw):
        d = dict(kind='species', title='', order='', family='', genus='', species='', identification_qualifier='', life_stage='',
                 species_other='', trip=str(self.trip.pk), site='', site_other='', day='', depth='', video_url='https://youtu.be/abcdefghijk')
        d.update(kw); return d
    def test_genus_plus_epithet_finds_the_species(self):
        form = SampleForm(self.data(genus='Chromodoris', species='strigata'))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['species'], self.species)
    def test_epithet_is_looked_up_within_the_genus(self):
        other = Species.objects.create(genus='Hypselodoris', species='strigata')
        form = SampleForm(self.data(genus='Hypselodoris', species='strigata'))
        self.assertTrue(form.is_valid(), form.errors); self.assertEqual(form.cleaned_data['species'], other)
    def test_epithet_that_does_not_exist_in_the_genus_is_an_error(self):
        form = SampleForm(self.data(genus='Chelidonura', species='strigata'))
        self.assertFalse(form.is_valid()); self.assertIn('species', form.errors)
    def test_open_nomenclature_epithets_and_variant_letter(self):
        sp = Species.objects.create(genus='Coryphellina', species='sp.')
        form = SampleForm(self.data(genus='Coryphellina', species='sp. A'))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['species'], sp); self.assertEqual(form.instance.undetermined_variant, 'A')
        s = form.save(commit=False); s.owner = self.user; s.save()
        self.assertEqual(SampleForm(instance=s).initial['species'], 'sp. A')
    def test_a_full_name_in_the_species_field_is_still_accepted(self):
        for genus in ('', 'Chromodoris'):
            form = SampleForm(self.data(genus=genus, species='Chromodoris strigata'))
            self.assertTrue(form.is_valid(), form.errors); self.assertEqual(form.cleaned_data['species'], self.species)


class SampleAdminListTests(TaxonomyBase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser('boss', password='pw-for-tests-1')
        self.client.force_login(self.admin)
        self.s = self.sample(species=self.species); self.s.save_reviewed(actor=self.admin)
        self.g = self.sample(kind=Sample.Kind.GENUS, genus='Chromodoris'); self.g.save_reviewed(actor=self.admin, approve=True)
    def post(self, **overrides):
        rows = [self.s, self.g]
        data = {'form-TOTAL_FORMS': '2', 'form-INITIAL_FORMS': '2', 'form-MIN_NUM_FORMS': '0', 'form-MAX_NUM_FORMS': '1000', '_save': 'Save'}
        for i, row in enumerate(rows):
            row.refresh_from_db()
            epithet = row.species.species if row.species_id else ''
            data.update({f'form-{i}-id': str(row.pk), f'form-{i}-order': row.order, f'form-{i}-family': row.family, f'form-{i}-genus': row.genus,
                         f'form-{i}-species': epithet, f'form-{i}-identification_qualifier': row.identification_qualifier, f'form-{i}-life_stage': row.life_stage})
        data.update(overrides)
        return self.client.post('/admin/observations/sample/', data, follow=True)
    def test_list_has_editable_taxonomy_columns_and_compact_filters(self):
        response = self.client.get('/admin/observations/sample/')
        self.assertEqual(response.status_code, 200)
        for name in ('order', 'family', 'genus', 'species', 'identification_qualifier', 'life_stage'):
            self.assertContains(response, f'name="form-0-{name}"')
        # order/family/genus/species suggest the known names through one shared list each
        for column in ('order', 'family', 'genus', 'species'):
            self.assertContains(response, f'<datalist id="sample-{column}-options">')
            self.assertContains(response, f'list="sample-{column}-options"')
        self.assertContains(response, '<option value="Chromodorididae">')
        # the species column holds the epithet only
        self.assertContains(response, 'value="strigata"')
        # long filters are dropdowns, and the panel is kept narrow
        self.assertContains(response, 'dropdown-filter'); self.assertContains(response, 'max-width: 210px')
    def test_unchanged_save_keeps_every_row(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.s.refresh_from_db(); self.g.refresh_from_db()
        self.assertEqual((self.s.species_id, self.s.genus, self.g.genus, self.g.species_id), (self.species.pk, 'Chromodoris', 'Chromodoris', None))
    def test_editing_the_species_and_qualifier_from_the_list(self):
        other = Species.objects.create(genus='Chromodoris', species='annae')
        response = self.post(**{'form-0-species': 'annae', 'form-0-identification_qualifier': 'cf.', 'form-0-life_stage': 'juv.'})
        self.assertEqual(response.status_code, 200)
        self.s.refresh_from_db()
        self.assertEqual((self.s.species_id, self.s.identification_qualifier, self.s.life_stage), (other.pk, 'cf.', 'juv.'))
    def test_an_unknown_species_in_the_list_is_rejected(self):
        response = self.post(**{'form-0-species': 'nonexistent'})
        self.assertContains(response, 'לא נמצא מין תואם')
        self.s.refresh_from_db(); self.assertEqual(self.s.species_id, self.species.pk)
    def test_a_genus_sample_row_can_change_its_genus(self):
        response = self.post(**{'form-1-genus': 'Chelidonura', 'form-1-family': '', 'form-1-order': ''})
        self.assertEqual(response.status_code, 200)
        self.g.refresh_from_db()
        self.assertEqual((self.g.genus, self.g.family, self.g.order), ('Chelidonura', 'Aglajidae', 'Cephalaspidea'))
    def test_long_filter_values_are_truncated_in_the_dropdown(self):
        trip = DiveTrip.objects.create(title='T' * 120, code='x' * 40, year=2024, country=self.country, region=self.region)
        Sample(owner=self.user, trip=trip, species=self.species, video_url='https://youtu.be/zzzzzzzzzzz').save()
        response = self.client.get('/admin/observations/sample/')
        self.assertNotContains(response, '>' + 'T' * 120)            # the visible option text is cut...
        self.assertRegex(response.content.decode(), 'title="[^"]*' + 'T' * 120 + '"')         # ...and the full text stays in the tooltip
    def test_change_form_has_working_dropdown_fields(self):
        response = self.client.get(f'/admin/observations/sample/{self.s.pk}/change/')
        self.assertEqual(response.status_code, 200)
        # regression: the inputs were escaped and shown as literal HTML text
        self.assertNotContains(response, '&lt;input'); self.assertNotContains(response, '&lt;datalist')
        for name in ('order', 'family', 'genus', 'species'):
            self.assertContains(response, f'<input type="text" name="{name}"')
        # suggestion lists for every level, filled by the shared cascade script
        for listing in ('order-options', 'family-options', 'genus-options', 'species-options'):
            self.assertContains(response, f'<datalist id="{listing}">')
        self.assertContains(response, 'list="genus-options"'); self.assertContains(response, 'list="species-options"')
        self.assertContains(response, '<option value="Chromodoris strigata">')
        self.assertContains(response, 'id="taxonomy"')
        self.assertContains(response, 'Taxonomic cascade')

    def test_datalist_widget_output_is_marked_safe(self):
        from django.utils.safestring import SafeString
        from .admin import DatalistTextInput
        self.assertIsInstance(DatalistTextInput(['a']).render('x', 'v'), SafeString)


class ReferenceTableTests(TaxonomyBase):
    """cf./aff. and juv. come from admin-editable reference tables, which also transfer."""
    def test_tables_are_seeded_and_new_values_can_be_added(self):
        from .models import IdentificationQualifier, LifeStage
        self.assertEqual(set(IdentificationQualifier.objects.values_list('code', flat=True)), {'cf.', 'aff.'})
        self.assertEqual(set(LifeStage.objects.values_list('code', flat=True)), {'juv.'})
        LifeStage.objects.create(code='ad.', name='בוגר', name_en='adult')
        form = SampleForm()
        self.assertIn(('ad.', 'ad. — בוגר'), list(form.fields['life_stage'].choices))
        s = self.sample(species=self.species, life_stage='ad.'); s.full_clean()
        self.assertEqual(s.taxon_label, 'Chromodoris strigata ad.')
    def test_a_value_missing_from_the_table_is_rejected(self):
        for field in ('identification_qualifier', 'life_stage'):
            with self.assertRaises(ValidationError) as ctx:
                self.sample(species=self.species, **{field: 'zz.'}).full_clean()
            self.assertIn(field, ctx.exception.message_dict)
    def test_selects_offer_the_table_values_and_managers_get_an_add_link(self):
        form = SampleForm()
        self.assertEqual([c[0] for c in form.fields['identification_qualifier'].choices], ['', 'aff.', 'cf.'])
        self.assertNotIn('/admin/', form['life_stage'].as_widget())
        form.enable_add_links()
        self.assertIn('/admin/observations/lifestage/add/', form['life_stage'].as_widget())
        self.assertIn('/admin/observations/identificationqualifier/add/', form['identification_qualifier'].as_widget())
    def test_public_edit_page_shows_add_links_only_to_staff(self):
        s = self.sample(species=self.species); s.save()
        staff = User.objects.create_user('staffer', password='pw-for-tests-4', is_staff=True)
        s.owner = staff; s.save()
        self.client.force_login(staff)
        url = f'/observations/{s.pk}/edit/'
        self.assertContains(self.client.get(url), '/admin/observations/lifestage/add/')
        plain = User.objects.create_user('plainuser', password='pw-for-tests-5')
        s.owner = plain; s.save()
        self.client.force_login(plain)
        self.assertNotContains(self.client.get(url), '/admin/observations/lifestage/add/')
    def test_admin_pages_for_the_tables_and_add_links_on_the_change_form(self):
        admin = User.objects.create_superuser('boss2', password='pw-for-tests-2'); self.client.force_login(admin)
        for name in ('identificationqualifier', 'lifestage'):
            self.assertEqual(self.client.get(f'/admin/observations/{name}/').status_code, 200)
            self.assertEqual(self.client.get(f'/admin/observations/{name}/add/').status_code, 200)
        s = self.sample(species=self.species); s.save()
        response = self.client.get(f'/admin/observations/sample/{s.pk}/change/')
        self.assertContains(response, '/admin/observations/identificationqualifier/add/')
    def test_full_name_field_sits_right_after_the_species_field(self):
        names = list(SampleForm().fields)
        self.assertEqual(names[names.index('species') + 1], 'full_name')
        self.assertEqual(SampleForm().fields['full_name'].label, 'השם המדעי המלא (כולל מחבר ותוספות)')
    def test_reference_tables_are_in_the_table_transfer_list_before_samples(self):
        keys = list(TABLES)
        self.assertIn('qualifiers', keys); self.assertIn('lifestages', keys)
        self.assertLess(keys.index('qualifiers'), keys.index('samples')); self.assertLess(keys.index('lifestages'), keys.index('samples'))
        admin = User.objects.create_superuser('boss3', password='pw-for-tests-3'); self.client.force_login(admin)
        response = self.client.get('/admin/table-transfer/')
        self.assertContains(response, 'qualifiers'); self.assertContains(response, 'lifestages')
    def test_reference_tables_roundtrip_through_table_transfer(self):
        from .models import IdentificationQualifier, LifeStage
        LifeStage.objects.create(code='ad.', name='בוגר', name_en='adult')
        for table, model in (('qualifiers', IdentificationQualifier), ('lifestages', LifeStage)):
            doc = json.loads(json.dumps(export_table(table)))
            self.assertEqual(set(doc['rows'][0]), {'code', 'name', 'name_en'})
            self.assertEqual({r['action'] for r in plan(doc)}, {'same'})
            # a new value is created, an edited one updated -- matched by its abbreviation
            doc['rows'].append({'code': 'sp.', 'name': 'מין לא מזוהה', 'name_en': 'unidentified'})
            doc['rows'][0]['name_en'] = 'changed'
            actions = {r['label']: r['action'] for r in plan(doc)}
            self.assertEqual(list(actions.values()).count('new'), 1); self.assertIn('update', actions.values())
    def test_samples_carry_the_new_fields_and_need_the_table_values_at_the_target(self):
        from .models import IdentificationQualifier
        s = self.sample(species=self.species, identification_qualifier='cf.', life_stage='juv.'); s.save_reviewed(actor=self.user)
        doc = json.loads(json.dumps(export_table('samples')))
        self.assertEqual((doc['rows'][0]['identification_qualifier'], doc['rows'][0]['life_stage']), ('cf.', 'juv.'))
        self.assertEqual(plan(doc)[0]['action'], 'same')
        IdentificationQualifier.objects.filter(code='cf.').delete()      # target environment without the table row
        self.assertEqual(plan(doc)[0]['action'], 'skipped')             # that row is not transferred


class FullNameColourTests(TaxonomyBase):
    def test_full_name_is_light_blue_on_the_public_form_and_the_admin(self):
        self.client.force_login(User.objects.create_superuser('boss4', password='pw-for-tests-6'))
        s = self.sample(species=self.species); s.save()
        for url in ('/observations/new/', f'/admin/observations/sample/{s.pk}/change/'):
            html = self.client.get(url).content.decode()
            self.assertIn('#id_full_name{color:#8fd3ff;-webkit-text-fill-color:#8fd3ff', html, url)


class Migration0044Tests(TransactionTestCase):
    before = [('observations', '0043_seed_qualifier_and_life_stage')]
    after = [('observations', '0044_fold_cf_species_into_catalog_species')]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_cf_species_are_folded_into_the_plain_species(self):
        old = self.migrate(self.before)
        g = lambda n: old.get_model('observations', n)
        owner = old.get_model('auth', 'User').objects.create(username='o')
        trip = g('DiveTrip').objects.create(title='t')
        country, sea = g('Country').objects.create(name='PH'), g('Sea').objects.create(name='SCS')
        mk = lambda genus, epithet, **kw: g('Species').objects.create(genus=genus, species=epithet, scientific_name=f'{genus} {epithet}', **kw)
        plain = mk('Chromodoris', 'strigata', formatted_author='(Rudman, 1982)', source_id='5YHD6')
        cf = mk('Chromodoris', 'cf. strigata', phylogenetic_order='313')
        lone = mk('Elysia', 'aff. pusilla', phylogenetic_order='C16')          # no plain twin
        keep = mk('Glossodoris', 'cincta')
        cf_keep = mk('Glossodoris', 'cf. cincta')
        sample = lambda sp, **kw: g('Sample').objects.create(owner=owner, trip=trip, species=sp, video_url=f'https://youtu.be/{sp.pk:011d}', **kw)
        s_cf, s_plain, s_lone, s_cf_keep = sample(cf), sample(plain), sample(lone), sample(cf_keep)
        area = lambda sp, smp, slug: g('SpeciesArea').objects.create(species=sp, country=country, sea=sea, defining_sample=smp, slug=slug)
        a_plain, a_cf = area(plain, s_plain, 'plain-slug'), area(cf, s_cf, 'cf-slug')
        a_cf_keep = area(cf_keep, s_cf_keep, 'cincta-cf-slug')                 # twin has no area: the row moves

        new = self.migrate(self.after)
        Sp, S, A = (new.get_model('observations', n) for n in ('Species', 'Sample', 'SpeciesArea'))
        self.assertFalse(Sp.objects.filter(species__regex=r'^(cf|aff)\.').exists())
        self.assertFalse(Sp.objects.filter(pk=cf.pk).exists())
        self.assertEqual(S.objects.get(pk=s_cf.pk).species_id, plain.pk)
        self.assertEqual(S.objects.get(pk=s_cf.pk).identification_qualifier, 'cf.')
        self.assertEqual(S.objects.get(pk=s_plain.pk).identification_qualifier, '')
        merged = Sp.objects.get(pk=plain.pk)
        self.assertEqual((merged.phylogenetic_order, merged.source_id), ('313', '5YHD6'))        # gap filled, own data kept
        self.assertEqual(merged.full_species_name_with_order, '313-Chromodoris strigata (Rudman, 1982)')
        self.assertEqual(list(A.objects.filter(species_id=plain.pk).values_list('slug', flat=True)), ['plain-slug'])
        moved = A.objects.get(pk=a_cf_keep.pk)
        self.assertEqual((moved.species_id, moved.slug), (keep.pk, 'cincta-cf-slug'))
        self.assertFalse(A.objects.filter(pk=a_cf.pk).exists())
        renamed = Sp.objects.get(pk=lone.pk)
        self.assertEqual((renamed.species, renamed.scientific_name), ('pusilla', 'Elysia pusilla'))
        self.assertEqual(S.objects.get(pk=s_lone.pk).identification_qualifier, 'aff.')
        self.assertEqual(S.objects.get(pk=s_cf_keep.pk).species_id, keep.pk)


class Migration0045Tests(TransactionTestCase):
    before = [('observations', '0044_fold_cf_species_into_catalog_species')]
    after = [('observations', '0045_fold_ocellatus_van_into_ocellatus')]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def setup_rows(self, with_twin):
        old = self.migrate(self.before)
        g = lambda n: old.get_model('observations', n)
        owner = old.get_model('auth', 'User').objects.create(username='o')
        trip = g('DiveTrip').objects.create(title='t')
        country, sea = g('Country').objects.create(name='PH'), g('Sea').objects.create(name='SCS')
        mk = lambda epithet, **kw: g('Species').objects.create(genus='Plakobranchus', species=epithet, scientific_name=f'Plakobranchus {epithet}', **kw)
        wrong = mk('ocellatus-van', phylogenetic_order='C22')
        twin = mk('ocellatus') if with_twin else None
        sample = g('Sample').objects.create(owner=owner, trip=trip, species=wrong, video_url='https://youtu.be/12345678901')
        area = g('SpeciesArea').objects.create(species=wrong, country=country, sea=sea, defining_sample=sample, slug='van-slug')
        return wrong, twin, sample, area

    def test_ocellatus_van_is_folded_into_ocellatus(self):
        wrong, twin, sample, area = self.setup_rows(True)
        new = self.migrate(self.after)
        Sp, S, A = (new.get_model('observations', n) for n in ('Species', 'Sample', 'SpeciesArea'))
        self.assertFalse(Sp.objects.filter(pk=wrong.pk).exists())
        merged = Sp.objects.get(pk=twin.pk)
        self.assertEqual((merged.author, merged.phylogenetic_order), ('van Hasselt, 1824', 'C22'))
        self.assertEqual(S.objects.get(pk=sample.pk).species_id, twin.pk)
        self.assertEqual(A.objects.get(pk=area.pk).species_id, twin.pk)

    def test_without_a_plain_twin_the_row_is_renamed(self):
        wrong, _, sample, _ = self.setup_rows(False)
        new = self.migrate(self.after)
        renamed = new.get_model('observations', 'Species').objects.get(pk=wrong.pk)
        self.assertEqual((renamed.species, renamed.scientific_name, renamed.author), ('ocellatus', 'Plakobranchus ocellatus', 'van Hasselt, 1824'))


class Migration0046Tests(TransactionTestCase):
    before = [('observations', '0045_fold_ocellatus_van_into_ocellatus')]
    after = [('observations', '0046_fold_fiona_pinnata_case_duplicate')]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def setup_rows(self, with_twin):
        old = self.migrate(self.before)
        g = lambda n: old.get_model('observations', n)
        owner = old.get_model('auth', 'User').objects.create(username='o')
        trip = g('DiveTrip').objects.create(title='t')
        country, sea = g('Country').objects.create(name='IL'), g('Sea').objects.create(name='Med')
        mk = lambda epithet, **kw: g('Species').objects.create(genus='Fiona', species=epithet, scientific_name=f'Fiona {epithet}', **kw)
        wrong = mk('Pinnata', phylogenetic_order='C5', author='typo author')
        twin = mk('pinnata', author='(Eschscholtz, 1831)') if with_twin else None
        sample = g('Sample').objects.create(owner=owner, trip=trip, species=wrong, video_url='https://youtu.be/12345678902')
        area = g('SpeciesArea').objects.create(species=wrong, country=country, sea=sea, defining_sample=sample, slug='fiona-slug')
        return wrong, twin, sample, area

    def test_case_duplicate_is_folded_into_the_proper_species(self):
        wrong, twin, sample, area = self.setup_rows(True)
        new = self.migrate(self.after)
        Sp, S, A = (new.get_model('observations', n) for n in ('Species', 'Sample', 'SpeciesArea'))
        self.assertFalse(Sp.objects.filter(pk=wrong.pk).exists())
        merged = Sp.objects.get(pk=twin.pk)
        self.assertEqual((merged.author, merged.phylogenetic_order), ('(Eschscholtz, 1831)', 'C5'))   # own author kept, gap filled
        self.assertEqual(S.objects.get(pk=sample.pk).species_id, twin.pk)
        moved = A.objects.get(pk=area.pk)
        self.assertEqual((moved.species_id, moved.slug), (twin.pk, 'fiona-slug'))

    def test_without_a_proper_twin_the_row_is_renamed(self):
        wrong, _, _, _ = self.setup_rows(False)
        new = self.migrate(self.after)
        renamed = new.get_model('observations', 'Species').objects.get(pk=wrong.pk)
        self.assertEqual((renamed.species, renamed.scientific_name), ('pinnata', 'Fiona pinnata'))


class Migration0047Tests(TransactionTestCase):
    before = [('observations', '0046_fold_fiona_pinnata_case_duplicate')]
    after = [('observations', '0047_species_authors_from_worms')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_blank_authors_are_filled_and_existing_ones_kept(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        Sp = old.get_model('observations', 'Species')
        blank = Sp.objects.create(genus='Thecacera', species='picta', scientific_name='Thecacera picta')
        kept = Sp.objects.create(genus='Tambja', species='kava', scientific_name='Tambja kava', author='my own')
        other = Sp.objects.create(genus='Thecacera', species='sp.', scientific_name='Thecacera sp.')
        executor = MigrationExecutor(connection)
        executor.migrate(self.after)
        Sp = executor.loader.project_state(self.after).apps.get_model('observations', 'Species')
        self.assertEqual(Sp.objects.get(pk=blank.pk).author, 'Baba, 1972')
        self.assertEqual(Sp.objects.get(pk=kept.pk).author, 'my own')
        self.assertEqual(Sp.objects.get(pk=other.pk).author, '')


class Migration0048Tests(TransactionTestCase):
    before = [('observations', '0047_species_authors_from_worms')]
    after = [('observations', '0048_nakamotoensis_and_reticulatus')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def rows(self, with_new):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        g = lambda n: old.get_model('observations', n)
        owner = old.get_model('auth', 'User').objects.create(username='o')
        trip = g('DiveTrip').objects.create(title='t')
        country, sea = g('Country').objects.create(name='PH'), g('Sea').objects.create(name='SCS')
        mk = lambda genus, epithet, **kw: g('Species').objects.create(genus=genus, species=epithet, scientific_name=f'{genus} {epithet}', **kw)
        old_sp = mk('Okenia', 'nakamotoensis', phylogenetic_order='C9')
        new_sp = mk('Ceratodoris', 'nakamotoensis') if with_new else None
        ret = mk('Goniobranchus', 'reticulatus')
        kept = mk('Goniobranchus', 'verrieri', author='mine')
        sample = g('Sample').objects.create(owner=owner, trip=trip, species=old_sp, video_url='https://youtu.be/12345678903')
        area = g('SpeciesArea').objects.create(species=old_sp, country=country, sea=sea, defining_sample=sample, slug='okenia-slug')
        return old_sp, new_sp, ret, sample, area

    def migrate_after(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.after)
        return executor.loader.project_state(self.after).apps

    def test_old_combination_is_folded_into_the_accepted_name_and_authors_are_set(self):
        old_sp, new_sp, ret, sample, area = self.rows(True)
        new = self.migrate_after()
        Sp, S, A = (new.get_model('observations', n) for n in ('Species', 'Sample', 'SpeciesArea'))
        self.assertFalse(Sp.objects.filter(pk=old_sp.pk).exists())
        merged = Sp.objects.get(pk=new_sp.pk)
        self.assertEqual((merged.author, merged.phylogenetic_order), ('(Hamatani, 2001)', 'C9'))
        self.assertEqual(S.objects.get(pk=sample.pk).species_id, new_sp.pk)
        self.assertEqual(A.objects.get(pk=area.pk).species_id, new_sp.pk)
        self.assertEqual(Sp.objects.get(pk=ret.pk).author, '(Quoy & Gaimard, 1832)')
        self.assertEqual(Sp.objects.get(genus='Goniobranchus', species='verrieri').author, 'mine')   # existing author kept

    def test_without_an_accepted_row_the_old_one_is_renamed(self):
        old_sp, _, _, _, _ = self.rows(False)
        new = self.migrate_after()
        renamed = new.get_model('observations', 'Species').objects.get(pk=old_sp.pk)
        self.assertEqual((renamed.genus, renamed.species, renamed.scientific_name, renamed.author),
                         ('Ceratodoris', 'nakamotoensis', 'Ceratodoris nakamotoensis', '(Hamatani, 2001)'))

    def test_an_existing_reticulatus_author_is_not_overwritten(self):
        _, _, ret, _, _ = self.rows(True)
        type(ret).objects.filter(pk=ret.pk).update(author='already there')
        new = self.migrate_after()
        self.assertEqual(new.get_model('observations', 'Species').objects.get(pk=ret.pk).author, 'already there')


class Migration0049Tests(TransactionTestCase):
    before = [('observations', '0048_nakamotoensis_and_reticulatus')]
    after = [('observations', '0049_species_authors_from_worms_match')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_blank_authors_filled_existing_kept_and_unknown_left_alone(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        Sp = executor.loader.project_state(self.before).apps.get_model('observations', 'Species')
        mk = lambda g, e, **kw: Sp.objects.create(genus=g, species=e, scientific_name=f'{g} {e}', **kw)
        blank, kept = mk('Phyllodesmium', 'crypticum'), mk('Samla', 'bilas', author='mine')
        no_authority, unknown = mk('Triopa', 'principis-walliae'), mk('Genus', 'unlisted')
        executor = MigrationExecutor(connection)
        executor.migrate(self.after)
        Sp = executor.loader.project_state(self.after).apps.get_model('observations', 'Species')
        author = lambda s: Sp.objects.get(pk=s.pk).author
        self.assertEqual(author(blank), 'Rudman, 1981')
        self.assertEqual(author(kept), 'mine')
        self.assertEqual((author(no_authority), author(unknown)), ('', ''))


class Migration0050Tests(TransactionTestCase):
    before = [('observations', '0049_species_authors_from_worms_match')]
    after = [('observations', '0050_accepted_names_for_four_species')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def setup_rows(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        g = lambda n: old.get_model('observations', n)
        owner = old.get_model('auth', 'User').objects.create(username='o')
        trip = g('DiveTrip').objects.create(title='t')
        country, sea = g('Country').objects.create(name='PH'), g('Sea').objects.create(name='SCS')
        order = g('TaxonOrder').objects.create(name='Nudibranchia')
        trin = g('TaxonFamily').objects.create(name='Trinchesiidae', order=order)
        g('TaxonGenus').objects.create(name='Phestilla', family=trin)
        mk = lambda genus, epithet, **kw: g('Species').objects.create(genus=genus, species=epithet, scientific_name=f'{genus} {epithet}', **kw)
        n = iter(range(10, 99))
        sample = lambda sp, **kw: g('Sample').objects.create(owner=owner, trip=trip, species=sp, kind='species',
                                                           video_url=f'https://youtu.be/123456789{next(n)}', **kw)
        rows = {}
        rows['old'] = mk('Tenellia', 'minor', author='(Rudman, 1981)', phylogenetic_order='713')
        rows['new'] = mk('Phestilla', 'minor', author='Rudman, 1981')
        rows['sample'] = sample(rows['old'], genus='Tenellia', family='StaleFamily', order='')
        rows['area'] = g('SpeciesArea').objects.create(species=rows['old'], country=country, sea=sea,
                                                       defining_sample=rows['sample'], slug='tenellia-minor')
        rows['dup_old'] = mk('Okenia', 'brunneomaculata', author='Gosliner, 2004', link='https://example.org/x')
        rows['dup_new'] = mk('Bermudella', 'brunneomaculata', author='(Gosliner, 2004)')
        rows['dup_sample'] = sample(rows['dup_new'], genus='Bermudella', family='Goniodorididae', order='Nudibranchia')
        rows['dup_area'] = g('SpeciesArea').objects.create(species=rows['dup_new'], country=country, sea=sea,
                                                           defining_sample=rows['dup_sample'], slug='bermudella')
        rows['dup_old_area'] = g('SpeciesArea').objects.create(species=rows['dup_old'], country=country, sea=sea,
                                                               defining_sample=rows['dup_sample'], slug='okenia-redundant')
        rows['ren'] = mk('Eubranchus', 'mandapamensis', author='(K. P. Rao, 1968)', full_species_name_with_order='709-Eubranchus mandapamensis (K. P. Rao, 1968)')
        rows['ren_sample'] = sample(rows['ren'], genus='Eubranchus', family='Eubranchidae', order='Nudibranchia')
        return rows

    def migrate_after(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.after)
        return executor.loader.project_state(self.after).apps

    def test_fold_moves_sample_and_area_and_refreshes_the_sample_text(self):
        r = self.setup_rows()
        new = self.migrate_after()
        Sp, S, A = (new.get_model('observations', n) for n in ('Species', 'Sample', 'SpeciesArea'))
        self.assertFalse(Sp.objects.filter(pk=r['old'].pk).exists())
        s = S.objects.get(pk=r['sample'].pk)
        self.assertEqual((s.species_id, s.genus, s.family, s.order), (r['new'].pk, 'Phestilla', 'Trinchesiidae', 'Nudibranchia'))
        self.assertEqual(A.objects.get(pk=r['area'].pk).species_id, r['new'].pk)       # slug kept
        self.assertEqual(A.objects.get(pk=r['area'].pk).slug, 'tenellia-minor')
        merged = Sp.objects.get(pk=r['new'].pk)
        self.assertEqual((merged.author, merged.phylogenetic_order), ('Rudman, 1981', '713'))
        self.assertEqual(merged.full_species_name_with_order, '713-Phestilla minor Rudman, 1981')

    def test_redundant_area_is_dropped_and_missing_fields_copied(self):
        r = self.setup_rows()
        new = self.migrate_after()
        Sp, A = new.get_model('observations', 'Species'), new.get_model('observations', 'SpeciesArea')
        self.assertFalse(Sp.objects.filter(pk=r['dup_old'].pk).exists())
        self.assertFalse(A.objects.filter(pk=r['dup_old_area'].pk).exists())
        self.assertTrue(A.objects.filter(pk=r['dup_area'].pk).exists())
        twin = Sp.objects.get(pk=r['dup_new'].pk)
        self.assertEqual((twin.author, twin.link), ('(Gosliner, 2004)', 'https://example.org/x'))   # existing author kept, blank link copied

    def test_without_an_accepted_row_the_old_one_is_renamed_with_the_given_author(self):
        r = self.setup_rows()
        new = self.migrate_after()
        Sp, S = new.get_model('observations', 'Species'), new.get_model('observations', 'Sample')
        sp = Sp.objects.get(pk=r['ren'].pk)
        self.assertEqual((sp.genus, sp.species, sp.scientific_name, sp.author),
                         ('Annulorhina', 'mandapamensis', 'Annulorhina mandapamensis', 'K. P. Rao, 1968'))
        self.assertEqual(sp.full_species_name_with_order, '709-Annulorhina mandapamensis (K. P. Rao, 1968)')
        s = S.objects.get(pk=r['ren_sample'].pk)
        self.assertEqual((s.genus, s.family, s.order), ('Annulorhina', 'Eubranchidae', 'Nudibranchia'))   # no TaxonGenus: family kept
