import base64
import io
import tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from django.test import TestCase,override_settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from .models import Sample,Species,Country,Sea,Region,DiveTrip
from .table_transfer import plan,apply,fingerprint,export_table
from django.utils.timezone import now as timezone_now

class MediaTransferTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.settings_override=override_settings(MEDIA_ROOT=self.temp.name,DATA_DIR=self.temp.name)
        self.settings_override.enable();self.addCleanup(self.settings_override.disable)
        user=User.objects.create_superuser('admin',password='testing')
        country=Country.objects.create(name='Israel');sea=Sea.objects.create(name='Red Sea')
        region=Region.objects.create(name='Eilat',country=country,sea=sea)
        trip=DiveTrip.objects.create(title='Eilat trip',year=2026,country=country,region=region)
        species=Species.objects.create(scientific_name='Test species')
        self.sample=Sample(owner=user,species=species,trip=trip)
        output=io.BytesIO();Image.new('RGB',(100,80),'blue').save(output,'JPEG')
        self.sample.image.save('original.jpg',ContentFile(output.getvalue()),save=False)
        self.sample.save_reviewed()
    def test_image_manager_download_upload_and_cleanup(self):
        from .image_manager import files
        self.client.force_login(self.sample.owner)
        old=Path(self.sample.image.path);row=files()[0]
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        raw=b''.join(response.streaming_content);response.close()
        response=self.client.post('/admin/images/',{'action':'upload','replace':'yes','images':SimpleUploadedFile('transfer.jpg',raw,content_type='image/jpeg')})
        self.assertEqual(response.status_code,302)
        self.sample.refresh_from_db();self.assertFalse(old.exists());self.assertTrue(Path(self.sample.image.path).exists())
        self.assertEqual(Sample.objects.count(),1)
    def test_image_manager_blocks_last_media_and_deletes_unused(self):
        from .image_manager import files
        self.client.force_login(self.sample.owner);row=files()[0]
        response=self.client.post('/admin/images/',{'action':'delete','confirm':'yes','selected':[row['token']]})
        self.assertContains(response,'המדיה היחידה');self.assertTrue(Path(self.sample.image.path).exists())
        self.sample.video_url='https://youtu.be/abcdefghijk';self.sample.save()
        response=self.client.post('/admin/images/',{'action':'delete','confirm':'yes','selected':[row['token']]})
        self.assertEqual(response.status_code,302);self.sample.refresh_from_db();self.assertFalse(self.sample.image)
        self.assertEqual(files(),[])
    def test_image_manager_sort_alpha_and_taxonomy(self):
        # self.sample's species ("Test species") has no genus or phylogenetic_order set,
        # so it should sort after any species that does specify them.
        from .image_manager import files
        zebra=Species.objects.create(genus='Zebra',species='stripey',phylogenetic_order='50')
        aardvark=Species.objects.create(genus='Aardvark',species='snouty',phylogenetic_order='10')
        def add_sample(species,filename,color):
            # A distinct color per call -- Sample.clean() now blocks two active samples
            # from sharing the exact same image, and two identically-sized same-color
            # JPEGs hash identically.
            output=io.BytesIO();Image.new('RGB',(60,40),color).save(output,'JPEG')
            sample=Sample(owner=self.sample.owner,species=species,trip=self.sample.trip)
            sample.image.save(filename,ContentFile(output.getvalue()),save=False)
            sample.save_reviewed();return sample
        add_sample(zebra,'z.jpg','red');add_sample(aardvark,'a.jpg','green')

        def names(sort):
            return [row['refs'][0].species.scientific_name for row in files(sort)]

        self.assertEqual(names('alpha'),['Aardvark snouty','Test species','Zebra stripey'])
        self.assertEqual(names('taxonomy'),['Aardvark snouty','Zebra stripey','Test species'])
        # file order is unaffected -- unrelated to species entirely
        self.assertEqual(set(names('file')),{'Aardvark snouty','Test species','Zebra stripey'})

    def test_image_manager_sort_view_and_redirect(self):
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/',{'sort':'alpha'}).content.decode()
        self.assertIn('<strong>לפי סדר אלפביתי (סוג ומין)</strong>',content)
        self.assertIn('href="?sort=taxonomy"',content)
        # an invalid value falls back to the default (alphabetical) rather than erroring
        content=self.client.get('/admin/images/',{'sort':'bogus'}).content.decode()
        self.assertIn('<strong>לפי סדר אלפביתי (סוג ומין)</strong>',content)
        # the chosen sort survives an action's redirect back to the page
        from .image_manager import files
        row=files()[0]
        self.sample.video_url='https://youtu.be/abcdefghijk';self.sample.save()
        response=self.client.post('/admin/images/?sort=taxonomy',{'action':'delete','confirm':'yes','selected':[row['token']]})
        self.assertEqual(response.status_code,302)
        self.assertEqual(response.url,'/admin/images/?sort=taxonomy')

    def test_image_manager_lists_using_observations_with_region_and_status(self):
        # Each image card must show which observation(s) actually use it -- with enough
        # detail (region, and a status flag when it isn't a normal published sample) to
        # tell otherwise-identical entries apart.
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('<ul>',content);self.assertIn(f'/observations/{self.sample.pk}/edit/',content)
        self.assertIn('Eilat',content)  # the region name, from self.sample.trip
        self.assertNotIn('ממתינה לאישור',content)  # self.sample is published -- no status suffix

        self.sample.status='pending';self.sample.save()
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('ממתינה לאישור',content)

        self.sample.soft_delete(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('תצפית מחוקה',content);self.assertNotIn('ממתינה לאישור',content)  # deleted wins over status

    def test_image_manager_authorization(self):
        self.assertEqual(self.client.get('/admin/images/').status_code,302)
        self.client.force_login(User.objects.create_user('staff',is_staff=True))
        self.assertEqual(self.client.get('/admin/images/').status_code,403)

    def test_files_flags_redundant_images(self):
        # redundant: every referencing Sample is soft-deleted, or there are no referencing
        # samples at all -- except a site image (the homepage photo), which is never
        # redundant even with zero Sample refs, since it's referenced from SiteImage, not
        # Sample.
        from .image_manager import files
        from .models import SiteImage
        sample_row=next(r for r in files() if r['refs'] and r['refs'][0].pk==self.sample.pk)
        self.assertFalse(sample_row['redundant'])
        orphan_path=Path(self.temp.name)/'orphan.jpg'
        Image.new('RGB',(10,10),'red').save(orphan_path,'JPEG')
        orphan_row=next(r for r in files() if r['name']=='orphan.jpg')
        self.assertTrue(orphan_row['redundant']);self.assertEqual(orphan_row['refs'],[])
        site_image=SiteImage(key='intro_photo')
        output=io.BytesIO();Image.new('RGB',(10,10),'blue').save(output,'JPEG')
        site_image.image.save('site.jpg',ContentFile(output.getvalue()),save=True)
        site_row=next(r for r in files() if r['name']==site_image.image.name)
        self.assertFalse(site_row['redundant'])
        self.sample.soft_delete(self.sample.owner)
        sample_row=next(r for r in files() if r['refs'] and r['refs'][0].pk==self.sample.pk)
        self.assertTrue(sample_row['redundant'])

    def test_export_manifest_action_returns_valid_json(self):
        # The export must be a small JSON listing each active, image-bearing sample's own
        # canonical filename (see Sample.canonical_image_name) -- not a hash of the stored
        # file's bytes, which differs between environments even for a successfully
        # transferred photo (the per-image transfer pipeline re-encodes on both legs), and
        # not an opaque id either: once every image is stored under the canonical scheme,
        # the plain filename itself is the stable, meaningful, cross-environment identity.
        import json
        self.client.force_login(self.sample.owner)
        response=self.client.post('/admin/images/',{'action':'export_manifest'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response['Content-Type'],'application/json; charset=utf-8')
        self.assertIn('attachment; filename="seaslugs-images-',response['Content-Disposition'])
        manifest=json.loads(response.content)
        self.assertEqual(manifest['format'],'seaslugs-image-manifest-v1')
        self.assertEqual(manifest['images'],[self.sample.image.name])

    def test_compare_manifest_action_reports_missing_and_only_here(self):
        # Diffing is by plain filename -- a name this environment doesn't have is "missing
        # here" (needs downloading from the other side); one only this environment has is
        # "only here" (informational, not an automatic deletion or transfer).
        import json
        self.client.force_login(self.sample.owner)
        other_manifest={'format':'seaslugs-image-manifest-v1','exported_at':'2026-01-01T00:00:00+00:00',
                        'images':['observations/elsewhere-species.jpg']}
        upload=SimpleUploadedFile('manifest.json',json.dumps(other_manifest).encode(),content_type='application/json')
        response=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload})
        self.assertEqual(response.status_code,200)
        content=response.content.decode()
        self.assertIn('observations/elsewhere-species.jpg',content)
        self.assertIn(self.sample.image.name,content)  # self.sample's own image, reported as only-here

    def test_compare_manifest_treats_a_name_shared_by_both_sides_as_already_synced(self):
        # Regression: comparing by raw file content used to report a successfully
        # transferred photo as missing on both sides at once, because the transfer
        # pipeline re-encodes the image on both the download and the upload leg, so its
        # bytes never match across environments even once it's fully in sync. Comparing by
        # the canonical filename itself (stable across that round trip, since it's built
        # from the trip code + species/title identity rather than from the file's bytes)
        # must treat this as already synced -- it shows up in neither list.
        import json
        self.client.force_login(self.sample.owner)
        other_manifest={'format':'seaslugs-image-manifest-v1','exported_at':'2026-01-01T00:00:00+00:00',
                        'images':[self.sample.image.name]}
        upload=SimpleUploadedFile('manifest.json',json.dumps(other_manifest).encode(),content_type='application/json')
        response=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload})
        self.assertEqual(response.status_code,200)
        content=response.content.decode()
        self.assertIn('אין תמונות חסרות כאן',content)
        self.assertIn('אין תמונות שקיימות רק כאן',content)

    def test_manifest_skips_a_sample_whose_image_file_is_missing_here(self):
        # A table transfer brings a sample's image name without the file itself; that photo
        # must count as missing here (not "already synced") so the comparison flags it.
        from .image_manager import build_manifest,compare_manifest
        name=self.sample.image.name
        self.assertEqual(build_manifest()['images'],[name])
        Path(self.sample.image.path).unlink()
        self.assertEqual(build_manifest()['images'],[])
        result=compare_manifest({'format':'seaslugs-image-manifest-v1','images':[name]})
        self.assertEqual((result['missing_here'],result['only_here']),([name],[]))

    def test_compare_manifest_reports_an_observation_whose_image_differs(self):
        # The same photo file exists on both sides, but one observation uses it only here --
        # the file lists agree, so only the per-observation assignments reveal it.
        import json
        from .image_manager import build_manifest,compare_manifest
        family=Sample(owner=self.sample.owner,kind='family',family='Flabellinidae',status='published')
        family.save()
        family.image.name=self.sample.image.name;family.save()
        other=build_manifest();other['assignments'][str(family.transfer_id)]=''
        result=compare_manifest(other)
        self.assertEqual((result['missing_here'],result['only_here']),([],[]))
        self.assertTrue(result['assignments_checked'])
        self.assertEqual([(r['sample'].pk,r['here'],r['there']) for r in result['different_image']],[(family.pk,self.sample.image.name,'')])
        # an older export without assignments still compares files, and says it couldn't check
        old={'format':'seaslugs-image-manifest-v1','images':other['images']}
        self.assertFalse(compare_manifest(old)['assignments_checked'])
        self.client.force_login(self.sample.owner)
        upload=SimpleUploadedFile('manifest.json',json.dumps(other).encode(),content_type='application/json')
        content=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload}).content.decode()
        self.assertIn('תצפיות שקיימות בשתי הסביבות עם תמונה שונה (1)',content)
        self.assertIn(f'/observations/{family.pk}/edit/',content);self.assertIn('ללא תמונה',content)

    def test_an_observation_shown_with_another_file_there_offers_this_environments_file_for_download(self):
        """An observation present in both environments with a different file name (a re-captioned photo saved
        under its new name, e.g. c-hypselodoris-skyleri.jpg here and c-hypselodoris-carnea.jpg there) lists this
        environment's file in different_image_names, and the page renders a button that marks it in the gallery
        for download -- uploaded there with "replace", it becomes that observation's image."""
        import json
        from .image_manager import build_manifest,compare_manifest
        other=build_manifest();name=self.sample.image.name
        other['assignments'][str(self.sample.transfer_id)]='observations/other-name.jpg'
        other['images']=sorted(set(other['images'])|{'observations/other-name.jpg'})
        result=compare_manifest(other)
        self.assertEqual([r['here'] for r in result['different_image']],[name])
        self.assertEqual(result['different_image_names'],[name])
        self.client.force_login(self.sample.owner)
        upload=SimpleUploadedFile('manifest.json',json.dumps(other).encode(),content_type='application/json')
        content=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload}).content.decode()
        self.assertIn('id="select-different-image"',content)
        names=json.loads(content.split('id="different-image-names" type="application/json">',1)[1].split('</script>',1)[0])
        self.assertEqual(names,[name])
        self.assertIn('אישור החלפת תמונות קיימות',content)
        # nothing to offer when the observation has no image here
        other['assignments'][str(self.sample.transfer_id)]=name
        self.assertEqual(compare_manifest(other)['different_image_names'],[])

    def test_compare_manifest_reports_a_same_named_file_with_different_content(self):
        from .image_manager import build_manifest,compare_manifest
        other=build_manifest();name=self.sample.image.name
        self.assertEqual(compare_manifest(other)['different_content'],[])
        here=other['files'][name]
        self.assertEqual(here[2],Path(self.sample.image.path).stat().st_size)
        other['files'][name]=['0'*64,here[1]+100,12345]
        result=compare_manifest(other)
        self.assertTrue(result['contents_checked'])
        row=result['different_content'][0]
        self.assertEqual((row['name'],row['newer'],row['size_here'],row['size_there']),(name,'there',here[2],12345))
        self.assertEqual(result['different_content_names'],[name])
        # an older export (hash and time only) still compares
        other['files'][name]=['0'*64,here[1]]
        self.assertIsNone(compare_manifest(other)['different_content'][0]['size_there'])
        self.client.force_login(self.sample.owner)
        import json
        other['files'][name]=['0'*64,here[1]+100,12345]
        upload=SimpleUploadedFile('manifest.json',json.dumps(other).encode(),content_type='application/json')
        content=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload}).content.decode()
        self.assertIn('id="select-different-content"',content);self.assertIn('id="different-content-names"',content)
        self.assertIn('<td>12.1\xa0ק&quot;ב</td>',content)

    def test_a_same_named_file_with_old_content_is_replaced_by_uploading_the_other_environments_version(self):
        # The Mac's genera-x.jpg held an old copy of a species photo; the website's genera-x.jpg is
        # the genus photo. Downloading it there and uploading it here (replace confirmed) keeps the
        # name and the genus observation, and swaps the content.
        import hashlib
        from .image_manager import files
        genus=Sample(owner=self.sample.owner,kind='genus',genus='Testgenus',status='published',trip=self.sample.trip)
        out=io.BytesIO();Image.new('RGB',(64,36),'purple').save(out,'JPEG')
        genus.image.save('genera-testgenus.jpg',ContentFile(out.getvalue()),save=False);genus.save()
        name=genus.image.name
        self.client.force_login(self.sample.owner)
        # "the other environment's" version: the same observation, another photo
        row=next(r for r in files() if r['name']==name)
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        raw=b''.join(response.streaming_content);response.close()
        with Image.open(io.BytesIO(raw)) as downloaded:
            exif=downloaded.getexif()
            replacement=io.BytesIO();Image.new('RGB',(64,36),'orange').save(replacement,'JPEG',exif=exif)
        response=self.client.post('/admin/images/',{'action':'upload','replace':'yes',
            'images':SimpleUploadedFile('genera-testgenus.jpg',replacement.getvalue(),content_type='image/jpeg')})
        self.assertEqual(response.status_code,302)
        genus.refresh_from_db()
        self.assertEqual(genus.kind,'genus')
        with Image.open(genus.image.path) as stored: self.assertGreater(stored.convert('RGB').getpixel((10,10))[1],60)   # orange, not purple
        self.assertEqual(Sample.objects.filter(image=genus.image.name).count(),1)

    def test_a_replace_upload_removes_the_replaced_file_under_another_name(self):
        """A replace upload removes the file it replaced (c-hypselodoris-carnea.jpg replaced by
        c-hypselodoris-skyleri.jpg) when no active observation shows it any more -- even if a soft-deleted
        observation still pointed at it (that reference is cleared) -- and names it in the message;
        a file another active observation still shows is kept."""
        from .image_manager import files
        self.client.force_login(self.sample.owner)
        row=next(r for r in files() if r['name']==self.sample.image.name)
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        raw=b''.join(response.streaming_content);response.close()
        with Image.open(io.BytesIO(raw)) as downloaded: exif=downloaded.getexif()
        # "there": the observation shows an older photo under another name, also held by a deleted observation
        old_name='observations/old-carnea.jpg'
        out=io.BytesIO();Image.new('RGB',(100,80),'red').save(out,'JPEG')
        Path(self.temp.name,old_name).write_bytes(out.getvalue())
        Sample.objects.filter(pk=self.sample.pk).update(image=old_name)
        ghost=Sample(owner=self.sample.owner,species=self.sample.species,trip=self.sample.trip,image=old_name)
        ghost.save();Sample.objects.filter(pk=ghost.pk).update(deleted_at=timezone_now())
        replacement=io.BytesIO();Image.new('RGB',(100,80),'green').save(replacement,'JPEG',exif=exif)
        response=self.client.post('/admin/images/',{'action':'upload','replace':'yes',
            'images':SimpleUploadedFile('new.jpg',replacement.getvalue(),content_type='image/jpeg')},follow=True)
        self.sample.refresh_from_db()
        self.assertNotEqual(self.sample.image.name,old_name)
        self.assertTrue(Path(self.sample.image.path).is_file())
        self.assertFalse(Path(self.temp.name,old_name).exists())
        self.assertEqual(Sample.objects.get(pk=ghost.pk).image.name,'')
        self.assertContains(response,'old-carnea.jpg')
        # a replaced file that another active observation still shows stays
        from .image_manager import remove_replaced_files
        self.assertEqual(remove_replaced_files({self.sample.image.name}),[])
        self.assertTrue(Path(self.sample.image.path).is_file())

    def test_a_genera_file_on_a_species_observation_or_another_file_on_a_genus_one_is_flagged(self):
        from .image_manager import files
        rows={r['name']:r for r in files()}
        self.assertEqual(rows[self.sample.image.name]['kind_mismatch'],[])        # species photo, species observation
        genus=Sample(owner=self.sample.owner,kind='genus',genus='Testgenus',status='published')
        out=io.BytesIO();Image.new('RGB',(30,20),'teal').save(out,'JPEG')
        genus.image.save('notrip-testgenus.jpg',ContentFile(out.getvalue()),save=False);genus.save()
        rows={r['name']:r for r in files()}
        self.assertEqual(rows[genus.image.name]['kind_mismatch'],[genus])
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('id="select-mismatch"',content);self.assertIn('data-mismatch="1"',content)
        self.assertIn('קובץ שאינו genera- / families- / orders- צריך להיות משויך לתצפיות מין',content)
        # ... and is renamed after its level with one button: the file and the observation follow
        row=next(r for r in files() if r['name']==genus.image.name)
        self.assertEqual(row['rename_to'],'observations/genera-testgenus.jpg')
        self.assertIn('name="rename_file"',content)
        old=Path(genus.image.path)
        response=self.client.post('/admin/images/',{'action':'delete','rename_file':row['token']})
        self.assertEqual(response.status_code,302)
        genus.refresh_from_db()
        self.assertEqual(genus.image.name,'observations/genera-testgenus.jpg')
        self.assertTrue(Path(genus.image.path).exists());self.assertFalse(old.exists())
        self.assertEqual(next(r for r in files() if r['name']==genus.image.name)['kind_mismatch'],[])

    def test_a_file_saved_again_with_other_bytes_but_the_same_picture_is_not_listed(self):
        # every download / transfer re-encodes the JPEG: other bytes, same picture
        from .image_manager import build_manifest,compare_manifest
        other=build_manifest();name=self.sample.image.name
        digest,mtime,size,picture=other['files'][name]
        other['files'][name]=['f'*64,mtime,size+10,picture]
        result=compare_manifest(other)
        self.assertEqual((result['different_content'],result['encoding_only']),([],1))

    def test_upload_accepts_up_to_150_photos(self):
        from .image_manager import MAX_UPLOAD_FILES
        self.assertEqual(MAX_UPLOAD_FILES,150)
        self.client.force_login(self.sample.owner)
        files=[SimpleUploadedFile(f'{n}.jpg',b'x',content_type='image/jpeg') for n in range(151)]
        self.assertContains(self.client.post('/admin/images/',{'action':'upload','images':files}),'בחרו בין תמונה אחת ל־150 תמונות.')

    def test_compare_manifest_rejects_malformed_file(self):
        self.client.force_login(self.sample.owner)
        upload=SimpleUploadedFile('manifest.json',b'{"format": "wrong"}',content_type='application/json')
        response=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload})
        self.assertContains(response,'קובץ השוואה לא תקין')

    def test_compare_manifest_marks_only_here_images_with_a_selectable_data_name(self):
        # The comparison view's "only here" list is informational text, but every image
        # actually sitting in this environment's own gallery below also carries the same
        # plain filename as a data-name attribute on its checkbox, and the "only here"
        # section renders a button plus the name list as JSON -- together these let the
        # page's own script pre-check exactly those boxes (so the admin can select all of
        # them for download in one click) without the view needing a dedicated endpoint.
        import json
        self.client.force_login(self.sample.owner)
        other_manifest={'format':'seaslugs-image-manifest-v1','exported_at':'2026-01-01T00:00:00+00:00','images':[]}
        upload=SimpleUploadedFile('manifest.json',json.dumps(other_manifest).encode(),content_type='application/json')
        response=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload})
        content_str=response.content.decode()
        self.assertIn('id="select-only-here"',content_str)
        self.assertIn('id="only-here-names"',content_str)
        self.assertIn(f'data-name="{self.sample.image.name}"',content_str)
        names=json.loads(content_str.split('id="only-here-names" type="application/json">',1)[1].split('</script>',1)[0])
        self.assertEqual(names,[self.sample.image.name])

    def test_compare_manifest_omits_the_select_button_when_nothing_is_only_here(self):
        import json
        self.client.force_login(self.sample.owner)
        other_manifest={'format':'seaslugs-image-manifest-v1','exported_at':'2026-01-01T00:00:00+00:00',
                        'images':[self.sample.image.name]}
        upload=SimpleUploadedFile('manifest.json',json.dumps(other_manifest).encode(),content_type='application/json')
        response=self.client.post('/admin/images/',{'action':'compare_manifest','manifest':upload})
        content_str=response.content.decode()
        self.assertNotIn('id="select-only-here"',content_str)
        self.assertNotIn('id="only-here-names"',content_str)

    def test_article_previews_are_not_listed_as_redundant_images(self):
        """An article's PDF preview (articles/thumbs/, Article.thumb_he/thumb_en) is no observation image: the image
        manager neither lists it nor offers it for deletion as "redundant" -- it belongs to its article and is
        managed on the article-files page."""
        from .image_manager import files
        from .models import Article
        thumbs = Path(self.temp.name) / 'articles' / 'thumbs'; thumbs.mkdir(parents=True)
        out = io.BytesIO(); Image.new('RGB', (40, 50), 'white').save(out, 'JPEG')
        (thumbs / 'some-article-en.jpg').write_bytes(out.getvalue())
        Article.objects.create(slug='some-article', title_he='מאמר', title_en='An article', thumb_en='articles/thumbs/some-article-en.jpg')
        names = [r['name'] for r in files()]
        self.assertNotIn('articles/thumbs/some-article-en.jpg', names)
        self.assertIn(self.sample.image.name, names)
        self.client.force_login(self.sample.owner)
        content = self.client.get('/admin/images/').content.decode()
        self.assertNotIn('some-article-en.jpg', content)
        self.assertTrue((thumbs / 'some-article-en.jpg').exists())

    def test_genus_identification_file_is_in_use_not_redundant(self):
        # A genus's identification image (shown on the genus page) has no Sample ref but is
        # referenced from TaxonGenus -- it must not be flagged redundant, its card names the
        # genus, it sorts alphabetically by that genus, and deleting it from here is refused.
        from .image_manager import files
        from .models import TaxonGenus
        output=io.BytesIO();Image.new('RGB',(10,10),'red').save(output,'JPEG')
        genus=TaxonGenus.objects.create(name='Aardvarkia')
        genus.identification_file.save('id.jpg',ContentFile(output.getvalue()),save=True)
        rows=files()
        row=next(r for r in rows if r['name']==genus.identification_file.name)
        self.assertFalse(row['redundant']);self.assertTrue(row['blocked'])
        self.assertEqual(row['identification_for'],[genus]);self.assertIn('aardvarkia',row['search'])
        self.assertEqual(rows[0]['name'],genus.identification_file.name)  # 'Aardvarkia' < 'Test species'
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('קובץ זיהוי בדף הסוג',content);self.assertIn('/genus/Aardvarkia/',content)
        response=self.client.post('/admin/images/',{'action':'delete','confirm':'yes','selected':[row['token']]})
        self.assertContains(response,'קובץ זיהוי של סוג');self.assertTrue(Path(genus.identification_file.path).exists())

    def test_kind_sort_groups_identification_then_order_family_genus_species(self):
        # Sort "by image kind": one card per level (taxon page) that shows the image, grouped
        # identification / order / family / genus / species / other; the badge counts levels.
        from .image_manager import files
        from .models import TaxonGenus,TaxonFamily,TaxonOrder,SpeciesArea
        def jpeg(color):
            out=io.BytesIO();Image.new('RGB',(10,10),color).save(out,'JPEG');return ContentFile(out.getvalue())
        genus=TaxonGenus.objects.create(name='Zygenus')
        genus.identification_file.save('id.jpg',jpeg('red'),save=True)
        made={}
        for kind,field,name in (('genus','genus','Bgenus'),('genus','genus','Agenus'),('family','family','Somefamily'),('order','order','Someorder')):
            sample=Sample(owner=self.sample.owner,kind=kind,**{field:name},status='published')
            sample.image.save(f'{name}.jpg',jpeg('green'),save=False);sample.save();made[name]=sample
        for name in ('Agenus','Bgenus'): TaxonGenus.objects.create(name=name)
        TaxonFamily.objects.create(name='Somefamily');TaxonOrder.objects.create(name='Someorder')
        # a sub-order row has no observations of its own: it shows its defining sample's image
        TaxonOrder.objects.create(name='Someorder',sub_order='Somesuborder',defining_sample=made['Bgenus'])
        # a family with no observation of its own: its page shows its defining sample's image
        TaxonFamily.objects.create(name='Otherfamily',defining_sample=made['Agenus'])
        self.assertTrue(SpeciesArea.objects.filter(species=self.sample.species).exists())
        orphan=Path(self.temp.name)/'aaa-orphan.jpg';Image.new('RGB',(10,10),'red').save(orphan,'JPEG')
        cards=files('kind')
        self.assertEqual([(c['name'],c['level']['label'] if c['level'] else None) for c in cards],[
            (genus.identification_file.name,None),(made['Someorder'].image.name,'Someorder'),(made['Bgenus'].image.name,'Somesuborder'),
            (made['Agenus'].image.name,'Otherfamily'),(made['Somefamily'].image.name,'Somefamily'),
            (made['Agenus'].image.name,'Agenus'),(made['Bgenus'].image.name,'Bgenus'),
            (self.sample.image.name,'Test species · Israel'),('aaa-orphan.jpg',None)])
        agenus=[c for c in cards if c['name']==made['Agenus'].image.name]
        self.assertEqual([c['level_count'] for c in agenus],[2,2])
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/',{'sort':'kind'}).content.decode()
        self.assertIn('<strong>לפי סוג התמונה</strong>',content)
        headings=('קבצי זיהוי של סוגים','תמונות של סדרות','תמונות של תתי-סדרות','תמונות של משפחות','תמונות של סוגים','תמונות של מינים','אחר (תמונות שאינן מוצגות באף רמה)')
        positions=[content.index('">'+h+' <span class="kind-count"') for h in headings]
        self.assertEqual(positions,sorted(positions))
        self.assertEqual(content.count('class="kind-heading"'),7)  # one heading per group, not per card (no superfamily here)
        self.assertIn('תמונות של משפחות <span class="kind-count" data-total="2">(2)</span>',content)
        self.assertIn('<span class="level-badge" title="מספר הרמות שבהן התמונה מוצגת">2</span>',content)
        self.assertIn('ברמה: <a href="/family/Otherfamily/"',content)
        self.assertIn(f'{len({c["name"] for c in cards})} קבצים',content)
        self.assertNotIn('class="kind-heading"',self.client.get('/admin/images/').content.decode())  # other sorts: no headings

    def test_identical_images_under_different_names_are_flagged(self):
        # A re-encoded copy of a photo saved under another name is the same image even though
        # its bytes differ; a different photo is not.
        from .image_manager import files
        root=Path(self.temp.name)
        # Solid colours all fingerprint alike, so use two different patterned photos.
        from PIL import ImageDraw
        def photo(extent):
            return Image.effect_mandelbrot((640,360),extent,100).convert('RGB')
        photo((-2.2,-1,1,1)).save(self.sample.image.path,'JPEG',quality=95)
        Image.open(self.sample.image.path).resize((480,270)).save(root/'copy.jpg','JPEG',quality=70)
        captioned=Image.open(self.sample.image.path).copy();ImageDraw.Draw(captioned).rectangle((10,335,90,347),fill="white")
        captioned.save(root/'captioned.jpg','JPEG')
        photo((-1.5,-0.6,0.2,0.6)).save(root/'other.jpg','JPEG')
        rows={r['name']:r for r in files()}
        original=self.sample.image.name
        self.assertIn((original,'exact'),rows['copy.jpg']['duplicates'])
        self.assertIn(('copy.jpg','exact'),rows[original]['duplicates'])
        self.assertEqual(rows['captioned.jpg']['duplicates'],[])     # a different caption: a different image
        self.assertEqual(rows['other.jpg']['duplicates'],[])
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertEqual(content.count('<article class="duplicate"'),2)
        self.assertNotIn('אותה תמונה עם כיתוב או סימון שונה',content)
        self.assertIn('תמונה זהה בשם אחר',content);self.assertIn('<p class="file-name">other.jpg</p>',content)

    def test_images_page_has_search_box_and_search_text(self):
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('id="image-search"',content)
        self.assertIn('data-search="',content);self.assertIn('test species',content);self.assertIn('eilat',content)

    def test_images_page_shows_redundant_badge_and_select_button(self):
        self.client.force_login(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('select-redundant',content)
        self.assertNotIn('תמונה מיותרת —',content)  # self.sample's image is still referenced
        self.sample.soft_delete(self.sample.owner)
        content=self.client.get('/admin/images/').content.decode()
        self.assertIn('תמונה מיותרת —',content)
    def test_image_manager_upload_names_colliding_new_samples_with_a_batch_local_suffix(self):
        # Regression: two brand-new (never matched to anything locally) COLLECTION-kind
        # rows in one upload batch, sharing a trip and a gallery title, would both compute
        # the exact same canonical name (see Sample.canonical_image_name) -- a plain
        # database query can't see the other one's pending name yet (neither is saved), so
        # without extra_used_names they'd collide. Build a real sample just to get a
        # validly EXIF-embedded download, then re-stamp a copy of it with a fresh
        # transfer_id AND video_url (so sample_plan() can't match it back to anything that
        # already exists, by either identity) before re-uploading two such copies together.
        import json,uuid
        from .image_manager import files
        source=Sample(owner=self.sample.owner,trip=self.sample.trip,kind=Sample.Kind.COLLECTION,
            title='Night dive highlights',video_url='https://youtu.be/11111111111')
        output=io.BytesIO();Image.new('RGB',(60,40),'red').save(output,'JPEG')
        source.image.save('source.jpg',ContentFile(output.getvalue()),save=False);source.save_reviewed()
        self.client.force_login(self.sample.owner)
        def restamped_copy(video_id):
            row=next(r for r in files() if source in r['refs'])
            response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
            raw=b''.join(response.streaming_content);response.close()
            with Image.open(io.BytesIO(raw)) as image:
                metadata=json.loads(base64.b64decode(image.getexif()[270][len('SeaSlugsB64:'):]).decode('utf-8'))
                metadata['transfer_id']=str(uuid.uuid4());metadata['video_url']=f'https://youtu.be/{video_id}'
                output=io.BytesIO();exif=Image.Exif();exif[270]='SeaSlugs:'+json.dumps(metadata,ensure_ascii=False)
                image.convert('RGB').save(output,'JPEG',exif=exif)
            return output.getvalue()
        upload_a=SimpleUploadedFile('a.jpg',restamped_copy('aaaaaaaaaaa'),content_type='image/jpeg')
        upload_b=SimpleUploadedFile('b.jpg',restamped_copy('bbbbbbbbbbb'),content_type='image/jpeg')
        response=self.client.post('/admin/images/',{'action':'upload','images':[upload_a,upload_b]})
        self.assertEqual(response.status_code,302,response.content)
        names=set(Sample.objects.filter(title='Night dive highlights').values_list('image',flat=True))
        self.assertEqual(len(names),3)  # source (its own non-canonical name) + the two new, canonical ones
        trip_code=self.sample.trip.code
        self.assertIn(f'observations/{trip_code}-night-dive-highlights.jpg',names)
        self.assertIn(f'observations/{trip_code}-night-dive-highlights-2.jpg',names)

    def test_image_manager_download_uses_the_samples_own_canonical_filename(self):
        # The download used to be named 'seaslugs-<transfer_id>.jpg' -- an opaque
        # identifier left over from before images had meaningful stored names at all. Now
        # that every active sample's image is named canonically (trip code + identity, see
        # Sample.canonical_image_name), the download should carry that same recognizable
        # name, matching what the admin already sees everywhere else (the gallery, the
        # comparison lists) instead of an unrelated UUID.
        from .image_manager import files
        self.client.force_login(self.sample.owner)
        row=next(r for r in files() if self.sample in r['refs'])
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        self.assertIn(f'filename="{Path(self.sample.image.name).name}"',response['Content-Disposition'])

    def test_image_manager_upload_skips_a_row_matching_a_locally_deleted_sample_without_crashing(self):
        # Regression: a batch upload containing a row whose transfer_id matches a sample
        # that exists here only as a soft-deleted record with no live replacement --
        # sample_plan()'s own 'skipped' branch, which returns {'object': None, ...} rather
        # than raising, exactly so the rest of a batch still transfers (see
        # test_deleted_target_with_no_live_replacement_skips_only_that_row for the same
        # behaviour via a plain table transfer) -- used to crash this handler outright with
        # an unhandled AttributeError ('NoneType' object has no attribute 'pk'), because it
        # assumed every planned row carried a real Sample. That shows up to an admin as a
        # blank, message-less failure. The rest of the batch must still go through, and the
        # admin must be told which row was skipped and why.
        from .image_manager import files
        other_species=Species.objects.create(scientific_name='Deleted-match species')
        deleted=Sample(owner=self.sample.owner,species=other_species,trip=self.sample.trip,kind=Sample.Kind.SPECIES)
        output=io.BytesIO();Image.new('RGB',(60,40),'purple').save(output,'JPEG')
        deleted.image.save('deleted-source.jpg',ContentFile(output.getvalue()),save=False)
        deleted.save_reviewed(actor=deleted.owner,approve=True)
        deleted_pk=deleted.pk
        deleted.soft_delete(deleted.owner)

        self.client.force_login(self.sample.owner)
        good_row=next(r for r in files() if self.sample in r['refs'])
        good_response=self.client.get('/admin/images/file/',{'file':good_row['token'],'download':'1'})
        good_raw=b''.join(good_response.streaming_content);good_response.close()
        deleted_row=next(r for r in files() if deleted in r['refs'])
        deleted_response=self.client.get('/admin/images/file/',{'file':deleted_row['token'],'download':'1'})
        deleted_raw=b''.join(deleted_response.streaming_content);deleted_response.close()

        response=self.client.post('/admin/images/',{'action':'upload','replace':'yes','images':[
            SimpleUploadedFile('good.jpg',good_raw,content_type='image/jpeg'),
            SimpleUploadedFile('deleted.jpg',deleted_raw,content_type='image/jpeg'),
        ]},follow=True)
        self.assertEqual(response.status_code,200)
        content_str=response.content.decode()
        self.assertIn('הועברו 1 תמונות',content_str)
        self.assertIn(f'#{deleted_pk}',content_str);self.assertIn('מסומנת כמחוקה',content_str)
        self.sample.refresh_from_db();self.assertTrue(Path(self.sample.image.path).exists())
        deleted.refresh_from_db();self.assertIsNotNone(deleted.deleted_at)
        self.assertEqual(Sample.objects.filter(species=other_species).count(),1)  # no duplicate created

    def test_image_manager_upload_skips_only_rows_needing_replace_confirmation(self):
        # Regression: a batch containing one row whose target sample already has an image
        # (and so needs the admin to tick "replace") used to raise and abort the WHOLE
        # batch when that box wasn't checked -- even rows for brand-new samples that have
        # no existing image to protect at all, and so need no confirmation whatsoever.
        # Only the row that actually needs confirmation should be skipped; every other row
        # in the same upload must still go through.
        import json,uuid
        from .image_manager import files
        self.client.force_login(self.sample.owner)
        existing_row=next(r for r in files() if self.sample in r['refs'])
        existing_response=self.client.get('/admin/images/file/',{'file':existing_row['token'],'download':'1'})
        existing_raw=b''.join(existing_response.streaming_content);existing_response.close()

        new_species=Species.objects.create(scientific_name='Brand new species')
        source=Sample(owner=self.sample.owner,species=new_species,trip=self.sample.trip,kind=Sample.Kind.SPECIES,
            video_url='https://youtu.be/22222222222')
        output=io.BytesIO();Image.new('RGB',(60,40),'green').save(output,'JPEG')
        source.image.save('new-source.jpg',ContentFile(output.getvalue()),save=False);source.save_reviewed()
        new_row=next(r for r in files() if source in r['refs'])
        new_response=self.client.get('/admin/images/file/',{'file':new_row['token'],'download':'1'})
        new_raw=b''.join(new_response.streaming_content);new_response.close()
        with Image.open(io.BytesIO(new_raw)) as image:
            metadata=json.loads(base64.b64decode(image.getexif()[270][len('SeaSlugsB64:'):]).decode('utf-8'))
            metadata['transfer_id']=str(uuid.uuid4());metadata['video_url']='https://youtu.be/33333333333'
            encoded=base64.b64encode(json.dumps(metadata,ensure_ascii=False).encode('utf-8')).decode('ascii')
            output=io.BytesIO();exif=Image.Exif();exif[270]='SeaSlugsB64:'+encoded
            image.convert('RGB').save(output,'JPEG',exif=exif)
        new_raw=output.getvalue()

        old_image_path=Path(self.sample.image.path)
        response=self.client.post('/admin/images/',{'action':'upload','images':[
            SimpleUploadedFile('existing.jpg',existing_raw,content_type='image/jpeg'),
            SimpleUploadedFile('new.jpg',new_raw,content_type='image/jpeg'),
        ]},follow=True)
        self.assertEqual(response.status_code,200)
        content_str=response.content.decode()
        self.assertIn('הועברו 1 תמונות',content_str)
        self.assertIn(f'#{self.sample.pk}',content_str);self.assertIn('כבר כוללת תמונה',content_str)
        self.sample.refresh_from_db();self.assertTrue(old_image_path.exists())  # untouched, no confirmation given
        self.assertEqual(Sample.objects.filter(species=new_species).count(),2)  # source + the new transferred row
        self.assertTrue(Sample.objects.filter(video_url__icontains='33333333333').exists())  # the new row's own transfer went through


    def test_image_manager_download_and_upload_preserves_hebrew_text(self):
        # Regression: EXIF's ImageDescription tag (270) is ASCII-only -- Pillow silently
        # replaces every non-ASCII character with '?' on write (confirmed directly against
        # Pillow, not assumed). Before the embedded metadata was base64-encoded, downloading
        # (and then re-uploading) any sample carrying Hebrew text -- a title, a site name,
        # anything non-ASCII -- silently corrupted it into question marks with no error at
        # all. Surfaced when a newly-added "missing site" error message came back reading
        # the site's name as literal question marks instead of its real (Hebrew) name.
        import base64,json as json_module
        hebrew_title='חוף מכמורת'
        source=Sample(owner=self.sample.owner,trip=self.sample.trip,kind=Sample.Kind.COLLECTION,
            title=hebrew_title,video_url='https://youtu.be/33333333333')
        output=io.BytesIO();Image.new('RGB',(60,40),'teal').save(output,'JPEG')
        source.image.save('hebrew.jpg',ContentFile(output.getvalue()),save=False);source.save_reviewed()
        self.client.force_login(source.owner)
        from .image_manager import files
        row=next(r for r in files() if source in r['refs'])
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        raw=b''.join(response.streaming_content);response.close()
        with Image.open(io.BytesIO(raw)) as downloaded:
            metadata=downloaded.getexif()[270]
        self.assertTrue(metadata.startswith('SeaSlugsB64:'))
        decoded=json_module.loads(base64.b64decode(metadata[len('SeaSlugsB64:'):]).decode('utf-8'))
        self.assertEqual(decoded['title'],hebrew_title)  # not mangled into '?????' already at download time
        response=self.client.post('/admin/images/',{'action':'upload','replace':'yes',
            'images':SimpleUploadedFile('transfer.jpg',raw,content_type='image/jpeg')})
        self.assertEqual(response.status_code,302,response.content)
        source.refresh_from_db();self.assertEqual(source.title,hebrew_title)

    def test_image_manager_upload_still_reads_the_older_unencoded_metadata_format(self):
        # Backward compatibility: a file downloaded before the base64 switch (or one built
        # directly the old way, as this test does) must still upload -- correctly, for the
        # realistic all-ASCII case this covers (any non-ASCII text in one would already have
        # been irrecoverably mangled into '?' at download time by Pillow itself, not by this
        # parsing step).
        import json as json_module
        from .image_manager import files
        self.client.force_login(self.sample.owner)
        row=next(r for r in files() if self.sample in r['refs'])
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        raw=b''.join(response.streaming_content);response.close()
        with Image.open(io.BytesIO(raw)) as image:
            metadata=json_module.loads(base64.b64decode(image.getexif()[270][len('SeaSlugsB64:'):]).decode('utf-8'))
            output=io.BytesIO();exif=Image.Exif();exif[270]='SeaSlugs:'+json_module.dumps(metadata,ensure_ascii=False)
            image.convert('RGB').save(output,'JPEG',exif=exif)
        response=self.client.post('/admin/images/',{'action':'upload','replace':'yes',
            'images':SimpleUploadedFile('old-format.jpg',output.getvalue(),content_type='image/jpeg')})
        self.assertEqual(response.status_code,302,response.content)

    def test_image_manager_upload_accepts_published_genus_kind_with_species_other(self):
        # Regression test: sample_plan() used to reject every published GENUS-kind sample
        # during transfer, because species_other holds the genus name itself -- the sample's
        # actual, permanent identification, not a placeholder "other" value awaiting a species
        # match -- and the 'אין לפרסם רשומה עם ערכי אחר' check didn't carve out the same GENUS
        # exception that Sample.publication_reasons()/save_reviewed() already do.
        from .image_manager import files
        genus_sample=Sample(owner=self.sample.owner,kind=Sample.Kind.GENUS,genus='Chelidonura',trip=self.sample.trip)
        output=io.BytesIO();Image.new('RGB',(60,40),'yellow').save(output,'JPEG')
        genus_sample.image.save('genus.jpg',ContentFile(output.getvalue()),save=False)
        genus_sample.save_reviewed(actor=genus_sample.owner,approve=True)
        self.assertEqual(genus_sample.status,'published')
        self.client.force_login(genus_sample.owner)
        row=next(r for r in files() if genus_sample in r['refs'])
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        raw=b''.join(response.streaming_content);response.close()
        response=self.client.post('/admin/images/',{'action':'upload','replace':'yes','images':SimpleUploadedFile('transfer.jpg',raw,content_type='image/jpeg')})
        self.assertEqual(response.status_code,302)
        genus_sample.refresh_from_db()
        self.assertEqual(genus_sample.status,'published');self.assertEqual(genus_sample.genus,'Chelidonura')

    def test_image_manager_upload_registers_a_newly_published_species_sample_in_speciesarea(self):
        # Regression: the upload handler saved a newly transferred, already-published
        # SPECIES-kind sample with a plain .save(), bypassing both
        # Sample.save_reviewed()'s own side effect and table_transfer.apply()'s mirror of
        # it for a plain table transfer -- so SpeciesArea (what actually drives the public
        # gallery; see config/views.py's own catalog queryset, built from
        # SpeciesArea.objects, not Sample directly) was never updated. The sample itself
        # was stored correctly and published, but never appeared in the gallery at all.
        import base64,json as json_module,uuid
        from .image_manager import files
        from .models import SpeciesArea
        new_species=Species.objects.create(scientific_name='Newly transferred species')
        source=Sample(owner=self.sample.owner,trip=self.sample.trip,kind=Sample.Kind.SPECIES,species=new_species,
            video_url='https://youtu.be/44444444444')
        output=io.BytesIO();Image.new('RGB',(60,40),'pink').save(output,'JPEG')
        source.image.save('newspecies.jpg',ContentFile(output.getvalue()),save=False)
        source.save_reviewed(actor=source.owner,approve=True)
        self.assertEqual(source.status,'published')
        self.assertTrue(SpeciesArea.objects.filter(species=new_species).exists())  # sanity: save_reviewed() itself registers it
        SpeciesArea.objects.filter(species=new_species).delete()  # simulate a target that never had this species registered

        self.client.force_login(source.owner)
        row=next(r for r in files() if source in r['refs'])
        response=self.client.get('/admin/images/file/',{'file':row['token'],'download':'1'})
        raw=b''.join(response.streaming_content);response.close()
        with Image.open(io.BytesIO(raw)) as image:
            metadata=json_module.loads(base64.b64decode(image.getexif()[270][len('SeaSlugsB64:'):]).decode('utf-8'))
            # A fresh transfer_id and video -- sample_plan() must treat this as a brand new
            # sample on this end, not a match back to source (already saved locally above).
            metadata['transfer_id']=str(uuid.uuid4());metadata['video_url']='https://youtu.be/55555555555'
            output=io.BytesIO();exif=Image.Exif();exif[270]='SeaSlugsB64:'+base64.b64encode(json_module.dumps(metadata,ensure_ascii=False).encode('utf-8')).decode('ascii')
            image.convert('RGB').save(output,'JPEG',exif=exif)
        response=self.client.post('/admin/images/',{'action':'upload','images':SimpleUploadedFile('new.jpg',output.getvalue(),content_type='image/jpeg')})
        self.assertEqual(response.status_code,302,response.content)
        self.assertTrue(SpeciesArea.objects.filter(species=new_species).exists())

    def test_json_export_and_update_copies_the_image_name_and_warns_when_its_file_is_missing(self):
        # A samples-table transfer copies which photo each observation shows (by file name);
        # a file not present here is still copied and reported, for image management to bring.
        import json
        self.client.force_login(self.sample.owner)
        response=self.client.post('/admin/table-transfer/',{'action':'export','table':'samples'})
        self.assertEqual(response['Content-Type'],'application/json; charset=utf-8')
        doc=json.loads(response.content);doc['rows'][0]['title']='Table update'
        self.assertEqual(doc['rows'][0]['gallery_source'],'')
        doc['rows'][0]['image']='observations/other-photo.jpg'
        response=self.client.post('/admin/table-transfer/',{'action':'preview','file':SimpleUploadedFile('table.json',json.dumps(doc).encode())})
        self.assertIn('token',response.context)
        self.assertContains(response,'observations/other-photo.jpg חסר ביעד')
        with patch('observations.table_transfer.create_backup',return_value=Path('backup.sqlite3')):
            response=self.client.post('/admin/table-transfer/',{'action':'apply','confirm':'yes','token':response.context['token']})
        self.assertEqual(response.status_code,302)
        self.sample.refresh_from_db();self.assertEqual(self.sample.title,'Table update');self.assertEqual(self.sample.image.name,'observations/other-photo.jpg')
    def test_samples_transfer_copies_a_gallery_image_by_its_owners_transfer_id(self):
        import uuid
        from .table_transfer import plan,apply,fingerprint
        reference=Sample(owner=self.sample.owner,kind='genus',genus='Testgenus',status='published',gallery_source=self.sample)
        reference.full_clean(exclude=['species','trip']);reference.save()
        self.assertEqual(reference.image.name,self.sample.image.name)
        doc=export_table('samples');doc['media_mode']='separate'
        row=next(r for r in doc['rows'] if r['transfer_id']==str(reference.transfer_id))
        self.assertEqual(row['gallery_source'],str(self.sample.transfer_id))
        # the reference arrives as a new observation in another environment: gallery image kept
        Sample.objects.filter(pk=reference.pk).delete()
        items=plan(doc);new=[i for i in items if i['action']=='new'][0]
        self.assertEqual(new['object'].gallery_source_id,self.sample.pk)
        with patch('observations.table_transfer.create_backup',return_value=Path('backup.sqlite3')):apply(doc,fingerprint())
        copied=Sample.objects.get(transfer_id=row['transfer_id'])
        self.assertEqual((copied.gallery_source_id,copied.image.name),(self.sample.pk,self.sample.image.name))
    def test_sample_transfer_names_the_missing_species_instead_of_a_generic_message(self):
        # A samples-table row referencing a species that doesn't exist in this environment's
        # species table (e.g. transferred in from an environment where it does) must say so
        # by name -- not a generic "missing reference value" -- so whoever is importing knows
        # exactly what to add to the species table (or fix) before importing again.
        from .table_transfer import plan
        doc=export_table('samples');doc['media_mode']='separate';doc['rows'][0]['species']='Nonexistent species'
        # the row is skipped with the reason (the rest of a file would still be applied)
        message = ' '.join(i['reason'] for i in plan(doc) if i['action'] == 'skipped')
        self.assertIn('Nonexistent species',message)
        self.assertIn('אינו קיים בטבלת המינים',message)
    def test_table_transfer_preview_reports_the_missing_species_by_name(self):
        # Same check, exercised through the actual file-upload endpoint (a samples-table
        # JSON file), rather than calling plan() directly -- the preview step must surface
        # the same specific message, and never reach an apply that could import the row.
        import json
        self.client.force_login(self.sample.owner)
        response=self.client.post('/admin/table-transfer/',{'action':'export','table':'samples'})
        doc=json.loads(response.content);doc['rows'][0]['species']='Nonexistent species'
        response=self.client.post('/admin/table-transfer/',{'action':'preview','file':SimpleUploadedFile('table.json',json.dumps(doc).encode())})
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Nonexistent species')
        self.assertContains(response,'אינו קיים בטבלת המינים')
        # the row is reported and skipped: applying would not import it
        self.assertTrue(all(i['action'] == 'skipped' for i in response.context['items']))
    def test_sample_transfer_names_the_missing_site_instead_of_a_generic_message(self):
        # Same treatment as the missing-species case just above -- a samples-table row
        # referencing a site that doesn't exist in this environment's sites table must name
        # it (and its region/country), not just say "site" the way the generic missing
        # reference-value message would, so whoever is importing knows exactly what to add.
        from .table_transfer import plan
        doc=export_table('samples');doc['media_mode']='separate'
        doc['rows'][0]['site']={'name':'Nonexistent site','region':'Eilat','country':'Israel'}
        message = ' '.join(i['reason'] for i in plan(doc) if i['action'] == 'skipped')
        self.assertIn('Nonexistent site',message)
        self.assertIn('אינו קיים בטבלת האתרים',message)
    def test_table_transfer_preview_reports_the_missing_site_by_name(self):
        import json
        self.client.force_login(self.sample.owner)
        response=self.client.post('/admin/table-transfer/',{'action':'export','table':'samples'})
        doc=json.loads(response.content)
        doc['rows'][0]['site']={'name':'Nonexistent site','region':'Eilat','country':'Israel'}
        response=self.client.post('/admin/table-transfer/',{'action':'preview','file':SimpleUploadedFile('table.json',json.dumps(doc).encode())})
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Nonexistent site')
        self.assertContains(response,'אינו קיים בטבלת האתרים')
        # the row is reported and skipped: applying would not import it
        self.assertTrue(all(i['action'] == 'skipped' for i in response.context['items']))
    def test_a_deleted_observation_is_exported_and_a_live_row_for_a_deleted_target_restores_it(self):
        # Deleted observations travel too (marked 'deleted'), so the source is the truth about deletions: a LIVE row whose
        # observation is deleted here means it was restored at the source -- the preview lists the restoration.
        other_species = Species.objects.create(scientific_name='Other species 4')
        deleted = Sample(owner=self.sample.owner, species=other_species, trip=self.sample.trip,
                         title='Gone', video_url='https://youtu.be/dQw4w9WgXcQ')
        deleted.save_reviewed(actor=deleted.owner, approve=True)
        deleted.soft_delete(deleted.owner)
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        marked = [r for r in doc['rows'] if r.get('deleted') == '1']
        self.assertEqual([r['transfer_id'] for r in marked], [str(deleted.transfer_id)])
        doc['rows'][0]['title'] = 'Updated title'   # self.sample's own row, unrelated
        items = plan(doc)
        self.assertEqual([i['action'] for i in items], ['update'])           # the deleted one is already deleted here: nothing to do
        # the same row, live: restored
        live = [dict(r) for r in doc['rows']]
        for r in live: r.pop('deleted', None)
        items = plan(dict(doc, rows=live))
        restored = next(i for i in items if i['object'].pk == deleted.pk)
        self.assertEqual(restored['action'], 'update')
        self.assertEqual(restored['changes'][0]['field'], 'שחזור')
        with patch('observations.table_transfer.create_backup', return_value=Path('test.sqlite3')):
            apply(dict(doc, rows=live), fingerprint())
        deleted.refresh_from_db(); self.assertIsNone(deleted.deleted_at)
        self.sample.refresh_from_db(); self.assertEqual(self.sample.title, 'Updated title')

    def test_a_deleted_row_deletes_the_live_observation_here_with_its_media(self):
        from django.core.files.storage import default_storage
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        name = self.sample.image.name
        row = next(r for r in doc['rows'] if r['transfer_id'] == str(self.sample.transfer_id))
        row['deleted'] = '1'; row['image'] = ''
        items = plan(doc)
        self.assertEqual([i['action'] for i in items], ['soft_delete'])
        with patch('observations.table_transfer.create_backup', return_value=Path('test.sqlite3')):
            apply(doc, fingerprint())
        self.sample.refresh_from_db()
        self.assertIsNotNone(self.sample.deleted_at)
        self.assertEqual(self.sample.image.name, '')
        if name: self.assertFalse(default_storage.exists(name))

    def test_a_deleted_row_for_an_observation_that_is_not_here_creates_nothing(self):
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        row = dict(doc['rows'][0], transfer_id='12345678-1234-5678-1234-567812345678', deleted='1')
        doc['rows'].append(row)
        self.assertEqual([i['action'] for i in plan(doc)], ['same'])

    def _deleted_sample(self, name, color='green', with_image=True):
        other = Species.objects.create(scientific_name=name)
        sample = Sample(owner=self.sample.owner, species=other, trip=self.sample.trip, title=name, video_url='https://youtu.be/dQw4w9WgXcQ')
        if with_image:
            output = io.BytesIO(); Image.new('RGB', (50, 40), color).save(output, 'JPEG')
            sample.image.save(name.replace(' ', '-') + '.jpg', ContentFile(output.getvalue()), save=False)
        sample.save_reviewed(actor=sample.owner, approve=True)
        sample.soft_delete(sample.owner)
        return sample

    def test_purge_removes_only_deleted_observations_missing_from_the_file(self):
        from django.core.files.storage import default_storage
        gone = self._deleted_sample('Purge me', 'green')
        kept_deleted = self._deleted_sample('Deleted both sides', 'red')
        gone_name = gone.image.name
        self.assertTrue(default_storage.exists(gone_name))
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        doc['rows'] = [r for r in doc['rows'] if r['transfer_id'] != str(gone.transfer_id)]   # the other environment has no such row
        self.assertEqual([i['action'] for i in plan(doc)], ['same'])           # off by default: nothing is purged
        doc['purge_missing'] = True
        items = plan(doc)
        self.assertEqual(sorted(i['action'] for i in items), ['purge', 'same'])
        self.assertEqual(next(i for i in items if i['action'] == 'purge')['object'].pk, gone.pk)
        with patch('observations.table_transfer.create_backup', return_value=Path('test.sqlite3')):
            apply(doc, fingerprint())
        self.assertFalse(Sample.objects.filter(pk=gone.pk).exists())
        self.assertFalse(default_storage.exists(gone_name))
        self.assertTrue(Sample.objects.filter(pk=kept_deleted.pk, deleted_at__isnull=False).exists())   # listed as deleted in the file: stays
        self.assertTrue(Sample.objects.filter(pk=self.sample.pk, deleted_at__isnull=True).exists())

    def test_purge_never_touches_live_observations_and_keeps_a_shared_file(self):
        from django.core.files.storage import default_storage
        gone = self._deleted_sample('Purge shared', 'green')
        mirror = Sample(owner=self.sample.owner, species=Species.objects.create(scientific_name='Mirror species'), trip=self.sample.trip, title='mirror',
                        kind=Sample.Kind.SPECIES, image=gone.image.name)
        Sample.objects.bulk_create([mirror])      # a live observation still showing the file
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        doc['rows'] = [r for r in doc['rows'] if r['transfer_id'] in (str(self.sample.transfer_id),)]   # the live mirror is missing from the file too
        doc['purge_missing'] = True
        with patch('observations.table_transfer.create_backup', return_value=Path('test.sqlite3')):
            apply(doc, fingerprint())
        self.assertFalse(Sample.objects.filter(pk=gone.pk).exists())
        self.assertTrue(Sample.objects.filter(pk=mirror.pk, deleted_at__isnull=True).exists())
        self.assertTrue(default_storage.exists(gone.image.name))

    def test_purge_with_an_empty_file_is_refused(self):
        self._deleted_sample('Purge empty', 'green')
        doc = export_table('samples'); doc['media_mode'] = 'separate'; doc['rows'] = []; doc['purge_missing'] = True
        with self.assertRaises(ValidationError): plan(doc)

    def test_purge_through_the_transfer_page_needs_the_extra_confirmation(self):
        import json
        gone = self._deleted_sample('Purge page', 'green')
        doc = export_table('samples')
        doc['rows'] = [r for r in doc['rows'] if r['transfer_id'] != str(gone.transfer_id)]
        self.client.force_login(self.sample.owner)
        def upload(**extra):
            return self.client.post('/admin/table-transfer/', dict(action='preview', file=SimpleUploadedFile('s.json', json.dumps(doc).encode(), content_type='application/json'), **extra))
        response = upload()
        self.assertNotContains(response, 'confirm_purge')                     # no purge without the option
        response = upload(purge_deleted='on')
        self.assertContains(response, 'confirm_purge'); self.assertContains(response, 'מחיקה סופית מהמסד')
        token = response.context['token']
        with patch('observations.table_transfer.create_backup', return_value=Path('test.sqlite3')):
            response = self.client.post('/admin/table-transfer/', {'action': 'apply', 'token': token, 'confirm': 'yes'})
            self.assertContains(response, 'יש לאשר את המחיקה הסופית'); self.assertTrue(Sample.objects.filter(pk=gone.pk).exists())
            response = self.client.post('/admin/table-transfer/', {'action': 'apply', 'token': token, 'confirm': 'yes', 'confirm_purge': 'yes'})
        self.assertEqual(response.status_code, 302); self.assertFalse(Sample.objects.filter(pk=gone.pk).exists())

    def test_purge_option_is_only_for_the_samples_table(self):
        import json
        self.client.force_login(self.sample.owner)
        doc = export_table('countries')
        response = self.client.post('/admin/table-transfer/', dict(action='preview', purge_deleted='on', file=SimpleUploadedFile('c.json', json.dumps(doc).encode(), content_type='application/json')))
        self.assertContains(response, 'מחיקה סופית זמינה רק לטבלת Samples')

    def test_a_file_that_only_deletes_observations_can_be_applied_from_the_page(self):
        import json
        doc = export_table('samples')
        row = next(r for r in doc['rows'] if r['transfer_id'] == str(self.sample.transfer_id))
        row['deleted'] = '1'; row['image'] = ''
        self.client.force_login(self.sample.owner)
        response = self.client.post('/admin/table-transfer/', dict(action='preview', file=SimpleUploadedFile('s.json', json.dumps(doc).encode(), content_type='application/json')))
        self.assertContains(response, 'בדקתי את השינויים')      # the apply form appears

    def test_missing_photo_skips_only_that_row(self):
        import uuid
        doc=export_table('samples');doc['media_mode']='separate'
        missing=dict(doc['rows'][0],transfer_id=str(uuid.uuid4()),title='Missing image',image='')
        doc['rows'][0]['title']='Changed';doc['rows'].append(missing)
        items=plan(doc);self.assertEqual([i['action'] for i in items],['update','skipped'])
        with patch('observations.table_transfer.create_backup',return_value=Path('backup.sqlite3')):apply(doc,fingerprint())
        self.sample.refresh_from_db();self.assertEqual(self.sample.title,'Changed');self.assertEqual(Sample.objects.count(),1)
    def test_sample_transfer_ignores_a_deleted_sample_sharing_the_same_video(self):
        # Regression test: a soft-deleted sample and a later, active replacement can
        # legitimately share the same YouTube video (the photographer re-entered the
        # observation under a new Sample after the old one was deleted) -- but
        # sample_plan()'s video-URL fallback match didn't exclude deleted samples from
        # its "more than one candidate" check, so this ordinary, already-resolved
        # situation blocked transfer of the ENTIRE samples table the moment any one such
        # video came up, with "לסרטון כמה תצפיות ביעד" -- even though only the still-active sample
        # should ever be considered a match for an incoming row.
        import uuid
        video_url = 'https://youtu.be/dQw4w9WgXcQ'
        # A species distinct from self.sample's own, so this test's two samples are the
        # only ones for this species+trip (self.sample sharing that pair too would trip
        # the unrelated "same species already in this trip" guard once candidate.pk is set).
        other_species = Species.objects.create(scientific_name='Other species')
        deleted = Sample(owner=self.sample.owner, species=other_species, trip=self.sample.trip,
                          video_url=video_url)
        deleted.save_reviewed(actor=deleted.owner, approve=True)
        deleted.soft_delete(deleted.owner)
        active = Sample(owner=self.sample.owner, species=other_species, trip=self.sample.trip,
                         video_url=video_url)
        active.save_reviewed(actor=active.owner, approve=True)
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        row = next(r for r in doc['rows'] if r['video_url'] == video_url and not r.get('deleted'))
        # An incoming row for the same video from another environment, with a transfer_id
        # that matches nothing locally (as if this video had never been transferred before).
        row['transfer_id'] = str(uuid.uuid4())
        row['title'] = 'Updated from source'
        items = plan(doc)  # must not raise
        matching = [i for i in items if i['object'] and i['object'].video_url == video_url]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]['object'].pk, active.pk)
        self.assertEqual(matching[0]['action'], 'update')

    def test_sample_transfer_resolves_to_the_live_sample_when_transfer_id_points_at_a_deleted_one(self):
        # Regression test: an observation gets transferred once (its transfer_id now matches
        # that same video in every environment), then later deleted locally and re-entered
        # under a brand-new Sample for the same video. The next transfer of that video still
        # carries the ORIGINAL transfer_id (unchanged in the source environment) -- which now
        # points, locally, at the deleted sample, while the video itself points at the live
        # replacement. This must resolve to the live replacement, not raise a conflict: the
        # deleted sample is history, not a competing match.
        other_species = Species.objects.create(scientific_name='Other species 3')
        video_url = 'https://youtu.be/dQw4w9WgXcQ'
        original = Sample(owner=self.sample.owner, species=other_species, trip=self.sample.trip,
                          title='Original', video_url=video_url)
        original.save_reviewed(actor=original.owner, approve=True)
        original_transfer_id = str(original.transfer_id)
        original.soft_delete(original.owner)
        replacement = Sample(owner=self.sample.owner, species=other_species, trip=self.sample.trip,
                             title='Replacement', video_url=video_url)
        replacement.save_reviewed(actor=replacement.owner, approve=True)
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        doc['rows'] = [r for r in doc['rows'] if not r.get('deleted')]      # the source has only the live row under that id
        row = next(r for r in doc['rows'] if r['video_url'] == video_url)
        row['transfer_id'] = original_transfer_id  # as if re-exported from the source, unchanged
        row['title'] = 'Updated from source'
        items = plan(doc)  # must not raise
        matching = [i for i in items if i['object'] and i['object'].video_url == video_url]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]['object'].pk, replacement.pk)
        self.assertEqual(matching[0]['action'], 'update')

    def test_sample_transfer_duplicate_video_error_names_the_conflicting_records(self):
        # A genuine duplicate (two ACTIVE samples sharing one video, an actual target-side
        # data problem the admin must fix) should still be rejected -- but the message must
        # name the video and each conflicting sample (pk, title/species, trip), not just say
        # generically that a conflict exists, so the admin knows exactly what to open and fix.
        other_species = Species.objects.create(scientific_name='Other species 2')
        video_url = 'https://youtu.be/dQw4w9WgXcQ'
        # Two ACTIVE samples sharing a video can't normally arise through the app itself --
        # Sample.clean() already blocks that -- but legacy data (a bulk import that bypassed
        # full_clean, or a pre-validation-era row) can still reach this state, and the
        # transfer tool must defend against it independently. Saving directly (bypassing
        # full_clean) constructs that same state on purpose, to exercise that defense.
        first = Sample(owner=self.sample.owner, species=other_species, trip=self.sample.trip,
                       title='First copy', video_url=video_url)
        first.save()
        second = Sample(owner=self.sample.owner, species=other_species, trip=self.sample.trip,
                        title='Second copy', video_url=video_url)
        second.save()
        doc = export_table('samples'); doc['media_mode'] = 'separate'
        row = next(r for r in doc['rows'] if r['video_url'] == video_url and not r.get('deleted'))
        import uuid
        row['transfer_id'] = str(uuid.uuid4())
        message = ' '.join(i['reason'] for i in plan(doc) if i['action'] == 'skipped')
        self.assertIn('dQw4w9WgXcQ', message)
        self.assertIn(f'#{first.pk}', message); self.assertIn('First copy', message)
        self.assertIn(f'#{second.pk}', message); self.assertIn('Second copy', message)

    def test_edit_view_stores_uploaded_image_by_canonical_name(self):
        # The live per-observation upload must name files by trip code + species (see
        # Sample.canonical_image_name) exactly like the bulk folder importer and the image
        # manager do, so the same observation resolves to the same, human-meaningful
        # filename regardless of which of those upload mechanisms created it, or in which
        # environment.
        output=io.BytesIO();Image.new('RGB',(80,60),'green').save(output,'JPEG');raw=output.getvalue()
        species2=Species.objects.create(scientific_name='Second species')
        species3=Species.objects.create(scientific_name='Third species')
        self.client.force_login(self.sample.owner)
        base={'kind':'species','species_other':'','site':'','site_other':'','day':'','depth':'','video_url':'','title':''}
        response=self.client.post('/observations/new/',dict(base,species=species2.scientific_name,trip=self.sample.trip.pk,
            image=SimpleUploadedFile('photo.jpg',raw,content_type='image/jpeg')))
        self.assertEqual(response.status_code,302)
        created=Sample.objects.get(species=species2)
        self.assertEqual(created.image.name,f'observations/{self.sample.trip.code}-second-species.jpg')
        # Regression: uploading the exact same bytes again, for a different sample, used to
        # silently reuse the same stored file -- now Sample.clean() blocks it outright (the
        # same photo may not be entered twice, full stop), so no second sample is created.
        response=self.client.post('/observations/new/',dict(base,species=species3.scientific_name,trip=self.sample.trip.pk,
            image=SimpleUploadedFile('photo-again.jpg',raw,content_type='image/jpeg')))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'התמונה הזו כבר קיימת בתצפית אחרת')
        self.assertFalse(Sample.objects.filter(species=species3).exists())


class DuplicateSpeciesInTripTests(TestCase):
    """A new observation for a species already observed on the same trip must not create a
    second row for it: views.edit folds it into the existing observation instead, updating
    whichever of image/video the new submission actually supplies (see views.edit and
    Sample.clean())."""
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.settings_override=override_settings(MEDIA_ROOT=self.temp.name,DATA_DIR=self.temp.name)
        self.settings_override.enable();self.addCleanup(self.settings_override.disable)
        self.owner=User.objects.create_superuser('admin2',password='testing')
        country=Country.objects.create(name='Israel');sea=Sea.objects.create(name='Red Sea')
        region=Region.objects.create(name='Eilat',country=country,sea=sea)
        self.trip=DiveTrip.objects.create(title='Eilat trip',year=2026,country=country,region=region)
        self.species=Species.objects.create(scientific_name='Test species')
        self.existing=Sample(owner=self.owner,species=self.species,trip=self.trip)
        output=io.BytesIO();Image.new('RGB',(100,80),'blue').save(output,'JPEG')
        self.existing.image.save('original.jpg',ContentFile(output.getvalue()),save=False)
        self.existing.save_reviewed()
        self.client.force_login(self.owner)
        self.base={'kind':'species','species_other':'','site':'','site_other':'','day':'','depth':'','video_url':'','title':''}

    def test_new_observation_of_same_species_and_trip_updates_the_existing_image_instead_of_duplicating(self):
        # setUp saved self.existing's image directly as plain 'original.jpg', predating the
        # canonical naming scheme -- the new upload must still land under the CANONICAL name
        # for this trip+species (see Sample.canonical_image_name), not reuse that old name.
        expected_name=self.existing.canonical_image_name()
        output=io.BytesIO();Image.new('RGB',(90,70),'red').save(output,'JPEG');raw=output.getvalue()
        response=self.client.post('/observations/new/',dict(self.base,species=self.species.scientific_name,trip=self.trip.pk,
            image=SimpleUploadedFile('new.jpg',raw,content_type='image/jpeg')))
        self.assertEqual(response.status_code,302)
        self.assertEqual(Sample.objects.filter(species=self.species,trip=self.trip).count(),1)
        self.existing.refresh_from_db()
        self.assertEqual(self.existing.image.name,expected_name)
        with Image.open(self.existing.image.path) as stored:
            self.assertEqual(stored.size,(90,70))  # confirms the file content was actually replaced
        # Replacing the photo a SECOND time must keep landing on that same canonical name
        # (overwriting it), not collide with itself and get bumped to a "-2" suffix.
        output2=io.BytesIO();Image.new('RGB',(50,40),'blue').save(output2,'JPEG')
        response=self.client.post(f'/observations/{self.existing.pk}/edit/',dict(self.base,species=self.species.scientific_name,trip=self.trip.pk,
            image=SimpleUploadedFile('newer.jpg',output2.getvalue(),content_type='image/jpeg')))
        self.assertEqual(response.status_code,302)
        self.existing.refresh_from_db()
        self.assertEqual(self.existing.image.name,expected_name)
        with Image.open(self.existing.image.path) as stored:
            self.assertEqual(stored.size,(50,40))

    def test_new_observation_of_same_species_and_trip_updates_the_existing_video_instead_of_duplicating(self):
        response=self.client.post('/observations/new/',dict(self.base,species=self.species.scientific_name,trip=self.trip.pk,
            video_url='https://youtu.be/22222222222'))
        self.assertEqual(response.status_code,302)
        self.assertEqual(Sample.objects.filter(species=self.species,trip=self.trip).count(),1)
        self.existing.refresh_from_db()
        self.assertEqual(self.existing.video_url,'https://youtu.be/22222222222')

    def test_same_species_on_a_different_trip_is_not_merged(self):
        other_trip=DiveTrip.objects.create(title='Other trip',year=2026,country=self.trip.country,region=self.trip.region)
        response=self.client.post('/observations/new/',dict(self.base,species=self.species.scientific_name,trip=other_trip.pk,
            video_url='https://youtu.be/33333333333'))
        self.assertEqual(response.status_code,302)
        self.assertEqual(Sample.objects.filter(species=self.species).count(),2)

    def test_editing_a_different_sample_into_a_collision_is_rejected_not_merged(self):
        other_species=Species.objects.create(scientific_name='Other species')
        other=Sample(owner=self.owner,species=other_species,trip=self.trip)
        output=io.BytesIO();Image.new('RGB',(60,40),'green').save(output,'JPEG')
        other.image.save('other.jpg',ContentFile(output.getvalue()),save=False)
        other.save_reviewed()
        response=self.client.post(f'/observations/{other.pk}/edit/',dict(self.base,species=self.species.scientific_name,trip=self.trip.pk,
            video_url='https://youtu.be/44444444444'))
        self.assertEqual(response.status_code,200)
        # the change of species into one already on the trip now asks what to do (see test_species_change.py) -- nothing is merged silently
        self.assertContains(response,'כבר קיים במסע זה בתצפית אחרת')
        other.refresh_from_db();self.existing.refresh_from_db()
        self.assertEqual(other.species_id,other_species.pk)
        self.assertNotEqual(self.existing.video_url,'https://youtu.be/44444444444')
