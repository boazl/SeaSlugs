"""The Lady Elliot Island 1998 collection (trip Z1) showed the photo of its Aplysia dactylomela observation, which the
owner deleted (issue #5). Pointing at a deleted observation's photo left it with no media, so the samples table
transfer refused it. It now shows the photo of the trip's other observation, Aplysia argus. Only while it still
points at the deleted one. Safe in both environments."""
from django.db import migrations

COLLECTION = 'f0b37912-8e04-445e-9f2f-8f881cc59bb9'
DELETED = '5a696f42-cd31-497e-b38d-ec1688576d85'
ARGUS = '322c4660-3aa3-456b-bcfa-3c4d15f1ccc5'


def forwards(apps, schema_editor):
    Sample = apps.get_model('observations', 'Sample')
    collection = Sample.objects.filter(transfer_id=COLLECTION, deleted_at__isnull=True).select_related('gallery_source').first()
    argus = Sample.objects.filter(transfer_id=ARGUS, deleted_at__isnull=True, gallery_source__isnull=True).exclude(image='').first()
    if collection is None or argus is None:
        return
    source = collection.gallery_source
    stale = source is not None and source.deleted_at is not None and str(source.transfer_id) == DELETED
    if not stale and not (source is None and not collection.image):
        return
    Sample.objects.filter(pk=collection.pk).update(gallery_source=argus, image=argus.image.name, image_hash=argus.image_hash)


class Migration(migrations.Migration):
    dependencies = [('observations', '0141_goniodoridella_romblon_photos')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
