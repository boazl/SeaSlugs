"""Owner's decision (issues #46, #47): two catalogue species had no family, superfamily or order. They take their
genus's classification in WoRMS, as every other species of the genus in the catalogue: Coryphellina sp. 1 --
Flabellinidae, Fionoidea, Nudibranchia; Tenellia sp. 17 -- Trinchesiidae, Fionoidea, Nudibranchia. Only empty fields
are filled. The issues are fixed. Safe in both environments, done once."""
from datetime import date

from django.db import migrations

FIXES = [
    ('Coryphellina sp. 1', 'Flabellinidae', 'e87415c5-19bd-55d8-807b-d31cba32b204'),
    ('Tenellia sp. 17', 'Trinchesiidae', '55b14e51-5d21-5f5d-bafd-8366552a31fc'),
]
DECISION = ('הוחלט ובוצע במיגרציה 0143: הסיווג הושלם בקטלוג לפי WoRMS – משפחה {family}, על-משפחה Fionoidea, '
            'בסדרה Nudibranchia (כמו שאר מיני הסוג).')


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    for name, family, issue_id in FIXES:
        species = Species.objects.filter(scientific_name=name).first()
        if species is None:
            continue
        changes = {}
        for field, value in (('family', family), ('superfamily', 'Fionoidea'), ('order', 'Nudibranchia')):
            if not getattr(species, field): changes[field] = value
        if changes:
            Species.objects.filter(pk=species.pk).update(**changes)
        issue = Issue.objects.filter(transfer_id=issue_id, status__in=('open', 'checking', 'decided')).first()
        if issue is not None:
            if not issue.decision.strip(): issue.decision = DECISION.format(family=family)
            issue.status = 'fixed'
            issue.action_catalog = 'done'
            if not issue.fixed_on: issue.fixed_on = date.today()
            issue.save()


class Migration(migrations.Migration):
    dependencies = [('observations', '0142_lady_elliot_collection_photo')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
