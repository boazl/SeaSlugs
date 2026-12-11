# Data only, requested and approved by the site owner (2026-12-11), from observations/data/taxa_content_2026_12.json:
#  * WoRMS names: the order rows "Acochlidiacea" -> "Acochlidiimorpha" (WoRMS superorder) and "Rhodopemorpha" ->
#    "Mesoneura" (WoRMS infraclass; Rhodope sits in Rhodopoidea / Rhodopidae with no order) -- on the orders table and on
#    the order text of species and observations, so the same rows keep matching on the Mac and on the live site.
#  * Hebrew names of some order rows (unique names for the nudibranch superfamilies, Pteropoda, Aplysiida).
#  * Description, identification and sources of five orders, and a description of every family -- filled only where
#    still blank, so text typed in the admin is never overwritten.
#  * The leftover "Nu" in the Hebrew description of Doridina is cleared.
import json
from pathlib import Path

from django.db import migrations

DATA = Path(__file__).resolve().parent.parent / 'data' / 'taxa_content_2026_12.json'
TEXT = ('description_he', 'description_en', 'identification_he', 'identification_en', 'sources')


def fill(obj, row):
    changed = False
    for name in TEXT:
        value = (row.get(name) or '').strip()
        if value and not (getattr(obj, name, '') or '').strip():
            setattr(obj, name, value)
            changed = True
    if changed:
        obj.save()


def run(apps, schema_editor):
    TaxonOrder = apps.get_model('observations', 'TaxonOrder')
    TaxonFamily = apps.get_model('observations', 'TaxonFamily')
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    data = json.loads(DATA.read_text(encoding='utf-8'))
    for old, new in data['renames']:
        TaxonOrder.objects.filter(name=old).update(name=new)
        Species.objects.filter(order=old).update(order=new)
        Sample.objects.filter(order=old).update(order=new)
    for name, sub_order, superfamily, name_he in data['names_he']:
        TaxonOrder.objects.filter(name=name, sub_order=sub_order, superfamily=superfamily).update(name_he=name_he)
    for row in data['orders']:
        for obj in TaxonOrder.objects.filter(name=row['name'], sub_order='', superfamily=''):
            fill(obj, row)
    for row in data['families']:
        for obj in TaxonFamily.objects.filter(name=row['name']):
            fill(obj, row)
    TaxonOrder.objects.filter(name='Nudibranchia', sub_order='Doridina', superfamily='', description_he='Nu').update(description_he='')


class Migration(migrations.Migration):

    dependencies = [
        ('observations', '0153_third_edition_species_added'),
    ]

    operations = [
        migrations.RunPython(run, migrations.RunPython.noop),
    ]
