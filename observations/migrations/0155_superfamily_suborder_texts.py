# Data only, requested by the site owner (2026-12-11): a description (Hebrew and English) for every sub-order and
# superfamily row of the orders table, from observations/data/taxa_content_2026_12b.json. Rows are matched by
# name + sub_order + superfamily; fields are filled only where still blank, so text typed in the admin is kept.
import json
from pathlib import Path

from django.db import migrations

DATA = Path(__file__).resolve().parent.parent / 'data' / 'taxa_content_2026_12b.json'


def run(apps, schema_editor):
    TaxonOrder = apps.get_model('observations', 'TaxonOrder')
    for row in json.loads(DATA.read_text(encoding='utf-8')):
        for obj in TaxonOrder.objects.filter(name=row['name'], sub_order=row['sub_order'], superfamily=row['superfamily']):
            changed = False
            for field in ('description_he', 'description_en'):
                if row[field] and not (getattr(obj, field) or '').strip():
                    setattr(obj, field, row[field])
                    changed = True
            if changed:
                obj.save()


class Migration(migrations.Migration):

    dependencies = [
        ('observations', '0154_order_family_texts'),
    ]

    operations = [
        migrations.RunPython(run, migrations.RunPython.noop),
    ]
