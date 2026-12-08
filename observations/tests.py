import tempfile
from datetime import date
from decimal import Decimal
from io import BytesIO
from django.test import TestCase, override_settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from .models import Country, Sea, Region, Site, Species, Sample, DiveTrip, SpeciesArea
from .forms import SampleForm, DiveTripForm

@override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class WorkflowTests(TestCase):
    def setUp(self):
        self.user=User.objects.create_user('owner',password='a-valid-password-927')
        self.other=User.objects.create_user('other',password='a-valid-password-927')
        self.country=Country.objects.create(name='Israel')
        self.sea=Sea.objects.create(name='Mediterranean')
        self.region=Region.objects.create(name='Akhziv',country=self.country,sea=self.sea)
        self.trip=DiveTrip.objects.create(title='Akhziv dive',year=2026,month=2,country=self.country,region=self.region)
        self.species=Species.objects.create(scientific_name='Test species')
    def record(self,**kwargs):
        # A distinct video_url per call by default (unless the caller passes its own
        # video_url/image), now that Sample.clean() blocks reusing the same photo/video
        # across two active samples -- most callers just need "a valid sample", not this
        # exact URL, and many tests create more than one sample per test method.
        if 'video_url' not in kwargs and 'image' not in kwargs:
            self._video_counter=getattr(self,'_video_counter',0)+1
            kwargs=dict(kwargs,video_url=f'https://youtu.be/{str(self._video_counter).zfill(11)}')
        data=dict(owner=self.user,species=self.species,trip=self.trip)
        data.update(kwargs)
        item=Sample(**data);item.save_reviewed();return item
    def data(self):
        return dict(species=self.species.scientific_name,trip=str(self.trip.pk),site='',video_url='https://youtu.be/abcdefghijk')
    def test_first_repeat_other_and_approval(self):
        first=self.record();self.assertEqual(first.status,'published')
        area=SpeciesArea.objects.get(species=self.species,country=self.country,sea=self.sea)
        self.assertEqual(area.defining_sample_id,first.pk)
        repeat=self.record();self.assertEqual(repeat.status,'published')
        # a second published sample of the same species+area is allowed, and does not
        # change which sample defines the species in the gallery
        area.refresh_from_db();self.assertEqual(area.defining_sample_id,first.pk)
        unknown=self.record(species=None,species_other='Unknown');self.assertEqual(unknown.status,'pending')
        with self.assertRaises(ValidationError):unknown.save_reviewed(actor=self.user,approve=True)
    def test_genus_kind_sample_with_species_other_can_be_approved_and_published(self):
        # A GENUS-kind sample identifies only a genus (via species_other, e.g. "Chromodoris"),
        # never a specific species -- unlike a SPECIES-kind sample's "other" escape hatch, this
        # is a deliberate, permanent identification, not an unresolved placeholder, so approval
        # must succeed even though species_other is set and species stays unlinked.
        genus_sample = Sample(owner=self.user, kind=Sample.Kind.GENUS, genus='Chromodoris',
                               trip=self.trip, video_url='https://youtu.be/abcdefghijk')
        genus_sample.save_reviewed(actor=self.user, approve=True)
        self.assertEqual(genus_sample.status, 'published')
        self.assertEqual(genus_sample.genus, 'Chromodoris')
        self.assertEqual(genus_sample.species_other, '')
        self.assertIsNone(genus_sample.species_id)
    def test_genus_kind_sample_publication_reasons_omit_the_species_other_warning(self):
        genus_sample = Sample.objects.create(owner=self.user, kind=Sample.Kind.GENUS, genus='Chromodoris',
                                              trip=self.trip, video_url='https://youtu.be/abcdefghijk')
        reasons = genus_sample.publication_reasons()
        self.assertFalse(any('להחליף את ערך המין' in reason for reason in reasons))
    def test_species_kind_sample_with_species_other_still_blocks_approval(self):
        # Unchanged regression coverage: the GENUS-kind exception must not leak into the
        # default SPECIES kind, where species_other remains an incomplete placeholder.
        species_other_sample = Sample(owner=self.user, species=None, species_other='Unknown species',
                                       trip=self.trip, video_url='https://youtu.be/abcdefghijk')
        species_other_sample.save_reviewed()
        self.assertEqual(species_other_sample.status, 'pending')
        with self.assertRaises(ValidationError):
            species_other_sample.save_reviewed(actor=self.user, approve=True)
        reasons = species_other_sample.publication_reasons()
        self.assertTrue(any('להחליף את ערך המין' in reason for reason in reasons))
    def test_form_other_and_invalid_date(self):
        d=self.data();d.update(species='',species_other='New species')
        form=SampleForm(d,instance=Sample(owner=self.user));self.assertTrue(form.is_valid(),form.errors)
        saved=form.save(commit=False);self.assertIsNone(saved.species_id);self.assertEqual(saved.species_other,'New species')
        saved.save_reviewed()
        d=self.data();d.update(day=30)  # self.trip is in February; the 30th does not exist
        self.assertFalse(SampleForm(d,instance=Sample(owner=self.user)).is_valid())
    def test_trip_form_rejects_mismatched_region(self):
        foreign=Country.objects.create(name='Other country')
        form=DiveTripForm(dict(title='Bad trip',country=str(foreign.pk),region=str(self.region.pk),year='2026'))
        self.assertFalse(form.is_valid())
    def test_trip_new_view_creates_trip_and_redirects_with_selection(self):
        self.client.force_login(self.user)
        other_region=Region.objects.create(name='Caesarea',country=self.country,sea=self.sea)
        response=self.client.post('/observations/trips/new/?next=/observations/new/',
            {'title':'New local dive','country':str(self.country.pk),'region':str(other_region.pk),'year':'2026','next':'/observations/new/'})
        self.assertEqual(response.status_code,302)
        new_trip=DiveTrip.objects.get(title='New local dive')
        self.assertEqual(response.url,f'/observations/new/?trip={new_trip.pk}')
        self.assertEqual(new_trip.region_id,other_region.pk)
    def test_ownership_visibility_and_soft_delete(self):
        item=self.record()
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(f'/observations/{item.pk}/remove/').status_code,404)
        self.assertEqual(self.client.get(f'/observations/{item.pk}/edit/').status_code,404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(f'/observations/{item.pk}/remove/').status_code,405)
        self.assertEqual(self.client.post(f'/observations/{item.pk}/remove/').status_code,302)
        item.refresh_from_db();self.assertIsNotNone(item.deleted_at)
        self.client.logout();self.assertEqual(self.client.get('/observations/').status_code,302)
        manager=User.objects.create_superuser('admin','admin@example.com','valid-password-912')
        self.client.force_login(manager);self.assertContains(self.client.get('/observations/'),'מחוקה')

    def test_admin_approve_skips_deleted_samples_with_a_warning(self):
        # A soft-deleted sample still shows its last status (e.g. "מפורסמת") in the admin
        # list -- easy to mistake for "already fine" -- but approving it is a deliberate
        # no-op; it must say so instead of leaving the deletion unexplained.
        manager=User.objects.create_superuser('admin','admin@example.com','valid-password-912')
        item=self.record();item.soft_delete(self.user)
        self.client.force_login(manager)
        response=self.client.post('/admin/observations/sample/',
            {'action':'approve','_selected_action':[str(item.pk)],'index':'0'},follow=True)
        item.refresh_from_db();self.assertIsNotNone(item.deleted_at)
        self.assertContains(response,'שחזור לבדיקה מחדש')

        response=self.client.post('/admin/observations/sample/',
            {'action':'restore','_selected_action':[str(item.pk)],'index':'0'},follow=True)
        item.refresh_from_db();self.assertIsNone(item.deleted_at);self.assertEqual(item.status,'published')

    def test_manager_can_edit_any_or_deleted_sample_but_others_cannot(self):
        # The image manager (and the observations list) point a manager straight at the
        # app's own edit form for any sample, including someone else's or an already
        # soft-deleted one -- everyone else stays limited to their own, active samples.
        item=self.record()
        manager=User.objects.create_superuser('admin','admin@example.com','valid-password-912')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f'/observations/{item.pk}/edit/').status_code,404)
        self.client.force_login(manager)
        self.assertEqual(self.client.get(f'/observations/{item.pk}/edit/').status_code,200)
        item.soft_delete(self.user)
        self.assertEqual(self.client.get(f'/observations/{item.pk}/edit/').status_code,200)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(f'/observations/{item.pk}/edit/').status_code,404)  # owner, but now deleted
    def test_form_upload_compressed(self):
        output=BytesIO();Image.new('RGB',(2000,1800),'blue').save(output,'PNG')
        form=SampleForm(self.data(),{'image':SimpleUploadedFile('test.png',output.getvalue(),content_type='image/png')},instance=Sample(owner=self.user))
        self.assertTrue(form.is_valid(),form.errors)
        image=Image.open(form.cleaned_data['image']);self.assertLessEqual(image.width,1920);self.assertLessEqual(image.height,1080);self.assertEqual(image.format,'JPEG')
    def test_photo_only_gallery_and_permissions(self):
        import json
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            output=BytesIO();Image.new('RGB',(3840,2160),'blue').save(output,'JPEG')
            data=self.data();data['video_url']=''
            form=SampleForm(data,{'image':SimpleUploadedFile('photo.jpg',output.getvalue(),content_type='image/jpeg')},instance=Sample(owner=self.user))
            self.assertTrue(form.is_valid(),form.errors)
            self.assertEqual(Image.open(form.cleaned_data['image']).size,(1920,1080))
            item=form.save(commit=False);item.save_reviewed()
            catalog=json.loads(self.client.get('/catalog.js').content.decode().removeprefix('window.SEASLUGS = ').removesuffix(';'))
            entry=catalog['species'][0]
            self.assertIsNone(entry['video_id']);self.assertEqual(entry['thumbnail'],entry['image_url']+'&size=thumb')
            url=f'/observations/{item.pk}/photo/'
            response=self.client.get(url);self.assertEqual(response.status_code,200);response.close()
            item.status='pending';item.save()
            self.assertEqual(self.client.get(url).status_code,404)
            self.client.force_login(self.user)
            response=self.client.get(url);self.assertEqual(response.status_code,200);response.close()
            cleared=dict(data,**{'image-clear':'on'})
            self.assertFalse(SampleForm(cleared,instance=item).is_valid())
            self.client.force_login(self.other);self.assertEqual(self.client.get(url).status_code,404)

    def test_media_required_and_small_photo_not_enlarged(self):
        data=self.data();data['video_url']=''
        form=SampleForm(data,instance=Sample(owner=self.user))
        self.assertFalse(form.is_valid());self.assertIn('video_url',form.errors)
        output=BytesIO();Image.new('RGB',(400,600),'blue').save(output,'PNG')
        form=SampleForm(data,{'image':SimpleUploadedFile('small.png',output.getvalue(),content_type='image/png')},instance=Sample(owner=self.user))
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(Image.open(form.cleaned_data['image']).size,(400,600))

    def test_routes_signup_no_privilege_escalation(self):
        for url in ['/observations/login/','/observations/signup/']:
            self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.get('/observations/new/').status_code,302)
        response=self.client.post('/observations/signup/',dict(username='fresh',email='fresh@example.com',password1='really-unusual-password-731',password2='really-unusual-password-731',is_staff='1',is_superuser='1'))
        self.assertEqual(response.status_code,302)
        user=User.objects.get(username='fresh');self.assertFalse(user.is_staff);self.assertFalse(user.is_superuser)
        self.assertEqual(self.client.get('/observations/profile/').status_code,200)
        self.assertEqual(self.client.get('/observations/partners/').status_code,200)
    def test_post_and_edit_rechecks_publication(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.post('/observations/new/',self.data()).status_code,302)
        item=Sample.objects.get();self.assertEqual(item.status,'published')
        d=self.data();d.update(species='',species_other='Needs identification')
        self.assertEqual(self.client.post(f'/observations/{item.pk}/edit/',d).status_code,302)
        item.refresh_from_db();self.assertEqual(item.status,'pending')
        self.client.logout();self.assertEqual(self.client.get('/observations/').status_code,302)

    def test_new_observation_success_message_is_highlighted_but_edit_is_not(self):
        # A brand-new observation's success notice should stand out from the page's other,
        # routine notices (profile saved, trip added, etc.) -- editing an existing one is
        # comparatively unremarkable and keeps the plain style.
        self.client.force_login(self.user)
        response=self.client.post('/observations/new/',self.data(),follow=True)
        self.assertContains(response,'class="notice new-observation"')
        item=Sample.objects.get()
        d=self.data();d.update(video_url='https://youtu.be/zzzzzzzzzzz')
        response=self.client.post(f'/observations/{item.pk}/edit/',d,follow=True)
        self.assertNotContains(response,'class="notice new-observation"')
        self.assertContains(response,'<p class="notice">')
    def test_species_search_browses_all_when_query_is_empty(self):
        # The species picker on the observation form opens as a browsable dropdown on
        # focus/click, before anything is typed -- so the endpoint it calls must return
        # results for an empty query too, not just for an actual search term.
        self.client.force_login(self.user)
        Species.objects.create(scientific_name='Aaa species')
        labels = self.client.get('/observations/species-search/').json()['results']
        labels = [row['label'] for row in labels]
        self.assertIn('Test species', labels)
        self.assertIn('Aaa species', labels)
        self.assertLess(labels.index('Aaa species'), labels.index('Test species'))

    def test_species_search_still_filters_by_query(self):
        self.client.force_login(self.user)
        Species.objects.create(scientific_name='Aaa species')
        results = self.client.get('/observations/species-search/?q=Test').json()['results']
        self.assertEqual([row['label'] for row in results], ['Test species'])

    def test_species_area_status_endpoint(self):
        # Drives the live "does this observation define the species / does the species
        # appear in the gallery" message on the edit form, which re-checks whenever the
        # species or trip field changes (a SpeciesArea is keyed by species+country+sea).
        self.client.force_login(self.user)
        resp = self.client.get('/observations/species-area-status/', {'species': 'Nope', 'trip': '999'}).json()
        self.assertEqual(resp, {'matched': False})

        first = self.record()  # the first published sample of a species+area becomes defining
        resp = self.client.get('/observations/species-area-status/',
            {'species': self.species.scientific_name, 'trip': self.trip.pk, 'sample': first.pk}).json()
        # no other sample of the species exists yet, so releasing it would leave the area empty
        self.assertIsNone(resp.pop('conflict'))      # nothing else of this species on the trip
        self.assertEqual(resp, {'matched': True, 'is_defining': True, 'appears': True, 'next': {'kind': 'single'}})

        second = self.record()  # a second published sample of the same species+area is not
        resp = self.client.get('/observations/species-area-status/',
            {'species': self.species.scientific_name, 'trip': self.trip.pk, 'sample': second.pk}).json()
        self.assertEqual(resp.pop('conflict')['id'], first.pk)   # the other observation of this species on the trip
        self.assertEqual(resp, {'matched': True, 'is_defining': False, 'appears': True, 'next': None})

        # a species with no published sample anywhere in this trip's area yet
        Species.objects.create(scientific_name='Not yet published')
        resp = self.client.get('/observations/species-area-status/',
            {'species': 'Not yet published', 'trip': self.trip.pk}).json()
        self.assertIsNone(resp.pop('conflict'))
        self.assertEqual(resp, {'matched': True, 'is_defining': False, 'appears': False, 'next': None})

    def test_species_area_status_endpoint_ignores_sp_qualifier_spacing(self):
        self.client.force_login(self.user)
        species=Species.objects.create(scientific_name='Tenellia sp. 18')
        self.record(species=species)
        resp = self.client.get('/observations/species-area-status/',
            {'species': 'Tenellia sp.18', 'trip': self.trip.pk}).json()
        self.assertEqual(resp.pop('conflict')['label'], 'Tenellia sp. 18')   # a new observation would duplicate this one
        self.assertEqual(resp, {'matched': True, 'is_defining': False, 'appears': True, 'next': None})

    def test_next_candidate_prefers_most_recent_with_media_then_falls_back(self):
        first = self.record()
        self.assertEqual(SpeciesArea.next_candidate(self.species.pk, self.country.pk, self.sea, first.pk), {'kind': 'single'})

        # a media-less sample can exist (bulk-imported data bypasses Sample.clean, which a
        # plain .save()/.create() does not run) -- next_candidate should notice it exists
        # without treating it as a usable replacement
        medialess = Sample.objects.create(owner=self.user, species=self.species, trip=self.trip,
            kind=Sample.Kind.SPECIES, status=Sample.Status.PUBLISHED, video_url='', image='')
        self.assertEqual(SpeciesArea.next_candidate(self.species.pk, self.country.pk, self.sea, first.pk), {'kind': 'without_media'})

        third = self.record()
        result = SpeciesArea.next_candidate(self.species.pk, self.country.pk, self.sea, first.pk)
        self.assertEqual(result, {'kind': 'with_media', 'sample': third})

        fourth = self.record()  # more recently created than third -- should now be preferred
        result = SpeciesArea.next_candidate(self.species.pk, self.country.pk, self.sea, first.pk)
        self.assertEqual(result, {'kind': 'with_media', 'sample': fourth})

    def test_species_field_matches_case_insensitively_and_edit_prefills_the_epithet(self):
        d=self.data();d.update(species=self.species.scientific_name.upper())
        form=SampleForm(d,instance=Sample(owner=self.user));self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['species'],self.species)
        item=form.save(commit=False);item.save_reviewed()
        # editing an existing item must show the species (epithet only -- the genus has its own
        # field), not its pk
        self.assertEqual(SampleForm(instance=item).initial['species'],self.species.species)
        self.assertEqual(SampleForm(instance=item).initial['genus'],self.species.genus)

    def test_species_field_matches_regardless_of_sp_qualifier_spacing(self):
        # A photographer may type "Tenellia sp.18" (no space) or paste it from a filename,
        # while the species table stores "Tenellia sp. 18" (or vice versa) -- either must
        # still resolve to the same species rather than being rejected as unrecognized.
        spaced=Species.objects.create(scientific_name='Tenellia sp. 18')
        d=self.data();d.update(species='Tenellia sp.18')
        form=SampleForm(d,instance=Sample(owner=self.user));self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['species'],spaced)

        unspaced=Species.objects.create(scientific_name='Doto sp.7')
        d=self.data();d.update(species='Doto sp. 7',video_url='https://youtu.be/zzzzzzzzzzz')
        form=SampleForm(d,instance=Sample(owner=self.user));self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['species'],unspaced)

    def test_species_field_resolves_undetermined_variant_letter_onto_the_sample(self):
        # Two visibly distinct, still-undescribed "sp." forms of the same genus share one
        # bare catalog row (there is no per-form row in Species any more -- see
        # Sample.undetermined_variant) -- typing the letter (with or without a space) must
        # still resolve to that one catalog species, with the letter itself recorded on the
        # sample, not silently dropped.
        bare=Species.objects.create(scientific_name='Coryphellina sp.')
        d=self.data();d.update(species='Coryphellina sp.A',video_url='https://youtu.be/aaaaaaaaaaa')
        form=SampleForm(d,instance=Sample(owner=self.user));self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['species'],bare)
        self.assertEqual(form.instance.undetermined_variant,'A')

        d=self.data();d.update(species='Coryphellina sp. B',video_url='https://youtu.be/bbbbbbbbbbb')
        form=SampleForm(d,instance=Sample(owner=self.user));self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['species'],bare)
        self.assertEqual(form.instance.undetermined_variant,'B')

        # The bare (unmarked) form resolves too, with no letter recorded.
        d=self.data();d.update(species='Coryphellina sp.',video_url='https://youtu.be/ccccccccccc')
        form=SampleForm(d,instance=Sample(owner=self.user));self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['species'],bare)
        self.assertEqual(form.instance.undetermined_variant,'')

    def test_species_options_datalist_and_visible_species_other(self):
        self.client.force_login(self.user)
        content=self.client.get('/observations/new/').content.decode()
        self.assertIn('<datalist id="species-options">',content)
        self.assertIn(f'<option value="{self.species.scientific_name}">',content)
        self.assertIn('list="species-options"',content)
        # species_other is a distinct, always-visible field -- the deliberate manual
        # override for a species that isn't in the table -- not something derived
        # silently from the species search box.
        self.assertIn('type="text" name="species_other"',content)

    def test_species_must_match_the_catalog_unless_other_is_specified(self):
        d=self.data();d.update(species='Nonexistent name')
        form=SampleForm(d,instance=Sample(owner=self.user))
        self.assertFalse(form.is_valid())
        self.assertIn('species',form.errors)
        d=self.data();d.update(species='Nonexistent name',species_other='Nonexistent name')
        form=SampleForm(d,instance=Sample(owner=self.user))
        self.assertTrue(form.is_valid(),form.errors)
        self.assertIsNone(form.cleaned_data['species'])
        self.assertEqual(form.cleaned_data['species_other'],'Nonexistent name')

    def test_observation_form_shows_image_thumbnail_preview(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            self.client.force_login(self.user)
            output=BytesIO();Image.new('RGB',(400,600),'blue').save(output,'PNG')
            data=dict(self.data(),image=SimpleUploadedFile('a.png',output.getvalue(),content_type='image/png'))
            self.assertEqual(self.client.post('/observations/new/',data).status_code,302)
            item=Sample.objects.get()
            content=self.client.get(f'/observations/{item.pk}/edit/').content.decode()
            self.assertIn(f'<img src="/observations/{item.pk}/photo/"',content)
            # a fresh, unsaved form has no existing image yet -- nothing to preview
            content=self.client.get('/observations/new/').content.decode()
            self.assertNotIn('<img src="/observations/',content)

    def test_observation_form_wires_up_the_live_defining_status_check(self):
        self.client.force_login(self.user)
        content=self.client.get('/observations/new/').content.decode()
        self.assertIn('id="defining-status"',content)
        self.assertIn('/observations/species-area-status/',content)
        self.assertIn('const sampleId=null;',content)  # new/unsaved sample
        # the release/delete-image/delete-video actions only make sense for a saved sample
        self.assertNotIn('id="release-species-form"',content)
        self.assertNotIn('id="delete-image-btn"',content)
        item=self.record()
        content=self.client.get(f'/observations/{item.pk}/edit/').content.decode()
        self.assertIn(f'const sampleId={item.pk};',content)
        self.assertIn(f'/observations/{item.pk}/action/',content)
        self.assertIn('id="release-species-form" hidden',content)  # hidden until the live check confirms it
        self.assertIn('id="delete-image-btn" data-has-image="" disabled',content)  # self.record() has no image
        self.assertIn('id="delete-video-btn" data-has-video="1" >',content)  # self.record() has a video_url, so not disabled

    def test_observation_action_requires_ownership_and_post(self):
        item = self.record()
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(f'/observations/{item.pk}/action/', {'action': 'release_species'}).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(f'/observations/{item.pk}/action/').status_code, 405)
        response = self.client.post(f'/observations/{item.pk}/action/', {'action': 'nonsense'}, follow=True)
        self.assertContains(response, 'פעולה לא מוכרת.')

    def test_observation_action_release_species_hands_off_to_next_candidate(self):
        self.client.force_login(self.user)
        first = self.record()
        second = self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        self.assertEqual(area.defining_sample_id, first.pk)

        # releasing a sample that isn't currently defining the species is a no-op with an error
        response = self.client.post(f'/observations/{second.pk}/action/', {'action': 'release_species'}, follow=True)
        self.assertContains(response, 'התצפית אינה מגדירה את המין כרגע.')
        area.refresh_from_db();self.assertEqual(area.defining_sample_id, first.pk)

        response = self.client.post(f'/observations/{first.pk}/action/', {'action': 'release_species'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f'/observations/{first.pk}/edit/')
        # first is released; second is still published, so it takes over as defining
        area.refresh_from_db();self.assertEqual(area.defining_sample_id, second.pk)

        # once second is the only published sample left (first has been withdrawn entirely,
        # not merely released), releasing it clears the area rather than handing off to first
        first.soft_delete(self.user)
        response = self.client.post(f'/observations/{second.pk}/action/', {'action': 'release_species'}, follow=True)
        self.assertContains(response, 'המין שנבחר אינו מופיע בגלריה.')
        area.refresh_from_db();self.assertIsNone(area.defining_sample_id)

    def test_observation_action_delete_image_and_video_blocked_while_defining(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            self.client.force_login(self.user)
            output = BytesIO();Image.new('RGB', (400, 600), 'blue').save(output, 'PNG')
            data = dict(self.data(), image=SimpleUploadedFile('a.png', output.getvalue(), content_type='image/png'))
            self.assertEqual(self.client.post('/observations/new/', data).status_code, 302)
            item = Sample.objects.get()
            self.assertTrue(item.image);image_name = item.image.name
            self.assertTrue(default_storage.exists(image_name))
            area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
            self.assertEqual(area.defining_sample_id, item.pk)  # the only sample -- currently defining

            for action, message in [('delete_image', 'לא ניתן למחוק את התמונה כאשר התצפית מגדירה את המין. יש להסיר קודם את התצפית מהמין.'),
                                     ('delete_video', 'לא ניתן למחוק את קישור הסרטון כאשר התצפית מגדירה את המין. יש להסיר קודם את התצפית מהמין.')]:
                response = self.client.post(f'/observations/{item.pk}/action/', {'action': action}, follow=True)
                self.assertContains(response, message)
            item.refresh_from_db()
            self.assertTrue(item.image);self.assertTrue(item.video_url);self.assertTrue(default_storage.exists(image_name))

            self.client.post(f'/observations/{item.pk}/action/', {'action': 'release_species'})
            area.refresh_from_db();self.assertIsNone(area.defining_sample_id)

            # no longer defining -- the file is genuinely deleted since nothing else uses it
            response = self.client.post(f'/observations/{item.pk}/action/', {'action': 'delete_image'}, follow=True)
            self.assertContains(response, 'התמונה נמחקה.')
            item.refresh_from_db();self.assertFalse(item.image);self.assertFalse(default_storage.exists(image_name))

            response = self.client.post(f'/observations/{item.pk}/action/', {'action': 'delete_video'}, follow=True)
            self.assertContains(response, 'קישור הסרטון נמחק.')
            item.refresh_from_db();self.assertEqual(item.video_url, '')

            # deleting again reports there is nothing left to delete rather than erroring
            response = self.client.post(f'/observations/{item.pk}/action/', {'action': 'delete_image'}, follow=True)
            self.assertContains(response, 'לתצפית זו אין תמונה.')

    def test_observation_action_delete_image_keeps_file_when_another_sample_shares_it(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            name = default_storage.save('observations/transfer/shared.jpg', ContentFile(b'fake-bytes'))
            a = Sample.objects.create(owner=self.user, species=self.species, trip=self.trip, image=name,
                video_url='', kind=Sample.Kind.SPECIES, status=Sample.Status.PUBLISHED)
            b = Sample.objects.create(owner=self.user, species=self.species, trip=self.trip, image=name,
                video_url='https://youtu.be/abcdefghijk', kind=Sample.Kind.SPECIES, status=Sample.Status.PUBLISHED)
            # created directly (not through save_reviewed), so no SpeciesArea claims either one yet
            self.assertFalse(SpeciesArea.objects.filter(species=self.species).exists())
            self.client.force_login(self.user)
            response = self.client.post(f'/observations/{a.pk}/action/', {'action': 'delete_image'}, follow=True)
            self.assertContains(response, 'התמונה נמחקה.')
            a.refresh_from_db();self.assertFalse(a.image)
            b.refresh_from_db();self.assertEqual(b.image, name)
            self.assertTrue(default_storage.exists(name))  # b still references it

    def test_listing_defaults_to_alphabetical_species_order(self):
        # The list is mainly used to find one specific observation to edit, which is much
        # easier scanning alphabetically than scanning by creation date.
        self.client.force_login(self.user)
        z_species = Species.objects.create(scientific_name='Zzz species')
        self.record()  # self.species is "Test species"
        self.record(species=z_species, species_other='')
        response = self.client.get('/observations/')
        self.assertEqual(response.context['sort'], 'species')
        names = [item.species.scientific_name for item in response.context['observations']]
        self.assertEqual(names, sorted(names))

    def test_listing_kind_filter_supports_genus_family_and_order_not_just_species_and_collection(self):
        # Regression: ?kind=genus (and family/order) used to be silently ignored -- the
        # filter only ever recognised 'species' and 'collection', a leftover from before
        # the GENUS/FAMILY/ORDER sample kinds existed, so picking any of those three in the
        # "סוג הרשומה" dropdown had no effect on the results at all.
        self.client.force_login(self.user)
        genus_species = Species.objects.create(scientific_name='Chelidonura varians', genus='Chelidonura')
        species_sample = self.record(species=genus_species, video_url='https://youtu.be/aaaaaaaaaaa')
        genus_sample = Sample(owner=self.user, kind=Sample.Kind.GENUS, species=None, genus='Chelidonura',
                               trip=self.trip, video_url='https://youtu.be/bbbbbbbbbbb')
        genus_sample.save_reviewed(actor=self.user, approve=True)
        response = self.client.get('/observations/?kind=genus')
        self.assertEqual([item.pk for item in response.context['observations']], [genus_sample.pk])
        response = self.client.get('/observations/?kind=species')
        self.assertEqual([item.pk for item in response.context['observations']], [species_sample.pk])

    def test_listing_genus_search_also_matches_the_genus_kind_sample_that_defines_it(self):
        # Regression: searching "סוג (Genus)" for a genus name matched only SPECIES-kind
        # samples (via species__genus) -- the one GENUS-kind sample that IS that genus
        # (identified through species_other, since it has no linked Species -- see
        # Sample.clean()) never showed up in its own search, with or without also filtering
        # by kind=genus.
        self.client.force_login(self.user)
        genus_species = Species.objects.create(scientific_name='Chelidonura varians', genus='Chelidonura')
        species_sample = self.record(species=genus_species, video_url='https://youtu.be/ccccccccccc')
        genus_sample = Sample(owner=self.user, kind=Sample.Kind.GENUS, species=None, genus='Chelidonura',
                               trip=self.trip, video_url='https://youtu.be/ddddddddddd')
        genus_sample.save_reviewed(actor=self.user, approve=True)
        response = self.client.get('/observations/?genus=Chelidonura')
        self.assertEqual({item.pk for item in response.context['observations']}, {species_sample.pk, genus_sample.pk})
        response = self.client.get('/observations/?genus=Chelidonura&kind=genus')
        self.assertEqual([item.pk for item in response.context['observations']], [genus_sample.pk])

    def test_listing_family_and_order_search_also_match_their_own_defining_sample(self):
        # Same fix as the genus search, for the FAMILY and ORDER sample kinds. Created
        # directly (not via save_reviewed()) since completing a FAMILY/ORDER-kind sample's
        # approval is a separate, unrelated concern from this listing-filter fix.
        self.client.force_login(self.user)
        family_sample = Sample.objects.create(owner=self.user, kind=Sample.Kind.FAMILY, species=None,
            family='Chromodorididae', trip=self.trip, video_url='https://youtu.be/eeeeeeeeeee',
            status=Sample.Status.PUBLISHED)
        order_sample = Sample.objects.create(owner=self.user, kind=Sample.Kind.ORDER, species=None,
            order='Nudibranchia', trip=self.trip, video_url='https://youtu.be/fffffffffff',
            status=Sample.Status.PUBLISHED)
        response = self.client.get('/observations/?family=Chromodorididae&kind=family')
        self.assertEqual([item.pk for item in response.context['observations']], [family_sample.pk])
        response = self.client.get('/observations/?order=Nudibranchia&kind=order')
        self.assertEqual([item.pk for item in response.context['observations']], [order_sample.pk])

    def test_edit_redirects_back_to_the_list_url_it_came_from(self):
        # Without an explicit ?next=, fall back to the plain list -- scrolled to the
        # saved observation rather than dropped at the top with no idea where it is.
        self.client.force_login(self.user)
        item = self.record()
        response = self.client.post(f'/observations/{item.pk}/edit/', self.data())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f'/observations/#obs-{item.pk}')

        # With ?next= pointing at the exact filtered/sorted list URL the "עריכה" link on
        # that page carries (and the hidden `next` field resubmitting it), land back on
        # that same URL, still anchored to this observation.
        list_url = '/observations/?sort=oldest&mine=1'
        data = self.data(); data['next'] = list_url
        response = self.client.post(f'/observations/{item.pk}/edit/?next={list_url}', data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f'{list_url}#obs-{item.pk}')

    def test_edit_rejects_an_unsafe_next_url(self):
        # `next` is attacker-influenceable (it round-trips through the URL and a hidden
        # form field), so an off-site target must never be honored.
        self.client.force_login(self.user)
        item = self.record()
        data = self.data(); data['next'] = 'https://evil.example/phish'
        response = self.client.post(f'/observations/{item.pk}/edit/?next=https://evil.example/phish', data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f'/observations/#obs-{item.pk}')

    def test_species_clean_rejects_last_observed_year_before_first(self):
        self.species.first_observed_year = 2020
        self.species.last_observed_year = 2015
        with self.assertRaises(ValidationError):
            self.species.full_clean()

    def test_species_clean_rejects_future_observed_year(self):
        self.species.first_observed_year = date.today().year + 1
        with self.assertRaises(ValidationError):
            self.species.full_clean()

    def test_species_clean_accepts_valid_observed_year_range(self):
        self.species.first_observed_year = 2018
        self.species.last_observed_year = 2024
        self.species.is_migrant = True
        self.species.habitat = 'שוניות אלמוגים'
        self.species.food = 'ספוגים'
        self.species.full_clean()  # must not raise

    def test_species_clean_rejects_size_to_below_size_from(self):
        self.species.size_from = Decimal('30')
        self.species.size_to = Decimal('20')
        with self.assertRaises(ValidationError):
            self.species.full_clean()

    def test_species_clean_rejects_size_max_below_typical_range(self):
        self.species.size_from = Decimal('10')
        self.species.size_to = Decimal('30')
        self.species.size_max = Decimal('20')
        with self.assertRaises(ValidationError):
            self.species.full_clean()

    def test_species_clean_accepts_valid_size_fields(self):
        self.species.size_from = Decimal('10')
        self.species.size_to = Decimal('30')
        self.species.size_max = Decimal('45')
        self.species.full_clean()  # must not raise

    def test_size_text_with_no_size_fields_is_empty(self):
        self.assertEqual(self.species.size_text('he'), '')
        self.assertEqual(self.species.size_text('en'), '')

    def test_size_text_full_range_and_max_hebrew(self):
        self.species.size_from = Decimal('10')
        self.species.size_to = Decimal('30')
        self.species.size_max = Decimal('45')
        self.assertEqual(self.species.size_text('he'), 'גודל: מ- 10מ״מ עד 30מ״מ גודל מקסימלי שנצפה 45מ״מ.')

    def test_size_text_full_range_and_max_english(self):
        self.species.size_from = Decimal('10')
        self.species.size_to = Decimal('30')
        self.species.size_max = Decimal('45')
        self.assertEqual(self.species.size_text('en'), 'Size: from 10mm to 30mm maximum observed size 45mm.')

    def test_size_text_range_without_max(self):
        self.species.size_from = Decimal('10')
        self.species.size_to = Decimal('30')
        self.assertEqual(self.species.size_text('he'), 'גודל: מ- 10מ״מ עד 30מ״מ.')

    def test_size_text_single_value_without_max(self):
        # Only one of size_from/size_to set -- written as a bare value, not a "from...to" range.
        self.species.size_to = Decimal('25.5')
        self.assertEqual(self.species.size_text('he'), 'גודל: 25.5מ״מ.')

    def test_size_text_single_value_with_max(self):
        self.species.size_from = Decimal('12')
        self.species.size_max = Decimal('18')
        self.assertEqual(self.species.size_text('he'), 'גודל: 12מ״מ גודל מקסימלי שנצפה 18מ״מ.')

    def test_size_text_max_only(self):
        self.species.size_max = Decimal('50')
        self.assertEqual(self.species.size_text('he'), 'גודל מקסימלי שנצפה 50מ״מ.')

    def test_undetermined_variant_keeps_distinct_sp_forms_of_one_genus_apart(self):
        # An undescribed species is sometimes only catalogued as "Genus sp." -- with no
        # way for the catalog itself to record that the photographer found two visibly
        # distinct such forms of the same genus. Sample.undetermined_variant (entered per
        # observation, not on Species -- see SampleForm.clean) is what tells them apart:
        # both share the one bare catalog row, but get their own SpeciesArea row (and so
        # their own gallery card and public page) as long as their letters differ.
        bare=Species.objects.create(scientific_name='Coryphellina sp.')
        first=self.record(species=bare,undetermined_variant='A')
        second=self.record(species=bare,undetermined_variant='B')
        self.assertEqual(first.status,'published');self.assertEqual(second.status,'published')
        area_a=SpeciesArea.objects.get(species=bare,country=self.country,sea=self.sea,undetermined_variant='A')
        area_b=SpeciesArea.objects.get(species=bare,country=self.country,sea=self.sea,undetermined_variant='B')
        self.assertEqual(area_a.defining_sample_id,first.pk)
        self.assertEqual(area_b.defining_sample_id,second.pk)
        self.assertNotEqual(area_a.pk,area_b.pk)
        self.assertNotEqual(area_a.slug,area_b.slug)

        # A second sample of the SAME variant is just another observation of that same
        # form -- same as the plain (no-variant) case -- not a third SpeciesArea row.
        third=self.record(species=bare,undetermined_variant='A')
        self.assertEqual(third.status,'published')
        self.assertEqual(SpeciesArea.objects.filter(species=bare,country=self.country,sea=self.sea).count(),2)
        area_a.refresh_from_db();self.assertEqual(area_a.defining_sample_id,first.pk)

    def test_article_pdf_rejects_non_pdf_extension(self):
        from .models import Article
        article = Article(slug='notes', title_he='הערות', pdf_he=SimpleUploadedFile('notes.txt', b'not a pdf', content_type='text/plain'))
        with self.assertRaises(ValidationError):
            article.full_clean()

    def test_dive_trip_kind_defaults_to_dive_and_thematic_choice_is_available(self):
        self.assertEqual(self.trip.kind, DiveTrip.Kind.DIVE)
        thematic = DiveTrip.objects.create(title='מינים מהגרים לספסיאניים', kind=DiveTrip.Kind.THEMATIC)
        thematic.full_clean()  # a thematic collection has no year/region and must still validate
        self.assertEqual(thematic.kind, 'thematic')

    def test_species_area_slug_auto_generated_and_stable(self):
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        self.assertTrue(area.slug)
        self.assertIn('test-species', area.slug)
        first_slug = area.slug
        area.save()
        area.refresh_from_db()
        self.assertEqual(area.slug, first_slug)

    def test_species_area_slug_handles_collisions_with_a_numeric_suffix(self):
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        base_slug = area.slug
        # A whitespace-only difference in the scientific name slugifies to the exact same
        # base string, so saving this second area (same country+sea) must trigger the
        # numeric-suffix fallback rather than violate the unique constraint.
        other_species = Species.objects.create(scientific_name='Test  species')
        other_area = SpeciesArea.objects.create(species=other_species, country=self.country, sea=self.sea)
        self.assertNotEqual(other_area.slug, base_slug)
        self.assertTrue(other_area.slug.startswith(base_slug))

    def test_species_page_returns_200_for_published_area_with_media(self):
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        response = self.client.get(f'/species/{area.slug}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.species.scientific_name)

    def test_species_page_404s_for_unknown_slug(self):
        response = self.client.get('/species/does-not-exist/')
        self.assertEqual(response.status_code, 404)

    def test_species_page_404s_when_area_has_no_published_samples(self):
        # An area row can exist (e.g. via the admin's "rebuild" action) without any actual
        # published sample behind it any more -- must not render an empty page for SEO.
        empty_species = Species.objects.create(scientific_name='Nothing published yet')
        area = SpeciesArea.objects.create(species=empty_species, country=self.country, sea=self.sea)
        response = self.client.get(f'/species/{area.slug}/')
        self.assertEqual(response.status_code, 404)

    def test_species_article_view_streams_the_pdf(self):
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        from .models import Article
        article = Article.objects.create(slug='paper', title_he='מאמר',
                                         pdf_he=SimpleUploadedFile('article.pdf', b'%PDF-1.4 fake', content_type='application/pdf'))
        self.species.articles.add(article)
        response = self.client.get(f'/species/{area.slug}/article.pdf', follow=True)     # the old address leads to the article
        self.assertEqual(response.redirect_chain[0][0], '/articles/paper/he.pdf')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')

    def test_species_article_view_404s_when_no_pdf_uploaded(self):
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        response = self.client.get(f'/species/{area.slug}/article.pdf')
        self.assertEqual(response.status_code, 404)

    def test_species_page_links_to_the_article_view_not_the_raw_media_url(self):
        # A direct .url link to MEDIA_ROOT 404s in production (nothing serves /media/
        # there outside DEBUG) -- the page must link through the dedicated view instead.
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        from .models import Article
        article = Article.objects.create(slug='paper', title_he='מאמר',
                                         pdf_he=SimpleUploadedFile('article.pdf', b'%PDF-1.4 fake', content_type='application/pdf'))
        self.species.articles.add(article)
        response = self.client.get(f'/species/{area.slug}/')
        self.assertContains(response, 'href="/articles/paper/he.pdf"')
        self.assertNotContains(response, 'media/articles/')

    def test_species_page_switches_description_language(self):
        self.species.description_he = 'תיאור בעברית'
        self.species.description_en = 'English description text'
        self.species.save()
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        he_response = self.client.get(f'/species/{area.slug}/')
        self.assertContains(he_response, 'תיאור בעברית')
        self.assertNotContains(he_response, 'English description text')
        en_response = self.client.get(f'/species/{area.slug}/?lang=en')
        self.assertContains(en_response, 'English description text')
        self.assertNotContains(en_response, 'תיאור בעברית')

    def test_species_page_always_shows_a_share_link(self):
        # Even with no description written yet, the page's canonical URL must be visible
        # (Boaz pastes it into Facebook/Instagram captions when posting a species video).
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        response = self.client.get(f'/species/{area.slug}/')
        self.assertContains(response, f'http://testserver/species/{area.slug}/')

    def test_species_page_language_toggle_link_points_at_the_other_language(self):
        self.record()
        area = SpeciesArea.objects.get(species=self.species, country=self.country, sea=self.sea)
        he_response = self.client.get(f'/species/{area.slug}/')
        self.assertContains(he_response, 'lang=en')
        en_response = self.client.get(f'/species/{area.slug}/?lang=en')
        self.assertContains(en_response, 'lang=he')

    def test_observations_listing_translates_filter_labels_when_lang_en(self):
        self.record()
        self.record(kind=Sample.Kind.GENUS, species=None, genus='Some genus')
        self.client.login(username='owner', password='a-valid-password-927')
        response = self.client.get('/observations/?lang=en')
        self.assertContains(response, 'Record type')
        self.assertContains(response, 'Reset filters')
        self.assertContains(response, '>Genus<')
        self.assertNotContains(response, 'סוג הרשומה')

    def test_language_preference_is_remembered_via_cookie(self):
        self.client.login(username='owner', password='a-valid-password-927')
        first = self.client.get('/observations/?lang=en')
        self.assertEqual(first.cookies['seaslugs_lang'].value, 'en')
        second = self.client.get('/observations/')
        self.assertContains(second, 'Reset filters')
