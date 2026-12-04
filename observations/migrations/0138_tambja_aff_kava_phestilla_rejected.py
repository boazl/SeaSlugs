"""Owner's decisions (29/11/2026):
- Issue #12: the Romblon observation #224 of Tambja kava (known for certain only from Vanuatu) becomes "Tambja aff. kava"
  -- very close to it but out of its known range -- with a note. The Fiji observation #486 stays as it is.
- Issue #14 (Phestilla minor, #127: "uncertain" genus allocation in WoRMS, no accepted alternative): rejected, low priority.
Photo label to fix: #224 "Tambja aff. kava Pola, Padula, Gosliner & Cervera, 2014". Safe in both environments, done once."""
from django.db import migrations

SAMPLE_224 = 'a6ec407e-8915-41e9-a62d-e140a65fb1f7'
ISSUE_12 = 'bede63e7-281c-5fae-b2e0-4babb493be46'
ISSUE_14 = 'c18f3216-b4f8-554f-a1ee-2e540ac217dd'
NOTE_HE = ('זיהוי לא ודאי (aff.): דומה מאוד ל-Tambja kava, אבל המין ידוע בוודאות רק מוונואטו, רחוק מהפיליפינים; '
           'Tambja amakusana מיפן דומה לו מאוד ונבדל רק אנטומית וגנטית.')
NOTE_EN = ('Uncertain identification (aff.): very close to Tambja kava, but that species is known for certain only from '
           'Vanuatu, far from the Philippines; Tambja amakusana from Japan is very similar and differs only anatomically '
           'and genetically.')
DECISION_12 = ("הוחלט (29/11/2026): #224 (רומבלון) – Tambja aff. kava, עם הערה; #486 (פיג'י) נשארת. בוצע במיגרציה 0138. "
               "נותר: הכיתוב בתמונה – 'Tambja aff. kava Pola, Padula, Gosliner & Cervera, 2014'.")
DECISION_14 = ('הוחלט (29/11/2026): נדחתה – אין שם מקובל חלופי ל-Phestilla minor; התצפית #127 נשארת. עדיפות נמוכה. '
               'בוצע במיגרציה 0138.')


def forwards(apps, schema_editor):
    Sample = apps.get_model('observations', 'Sample')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    sample = Sample.objects.filter(transfer_id=SAMPLE_224, species__scientific_name='Tambja kava',
                                   identification_qualifier='').first()
    if sample is not None:
        changes = {'identification_qualifier': 'aff.'}
        if not sample.note_he.strip(): changes['note_he'] = NOTE_HE
        if not sample.note_en.strip(): changes['note_en'] = NOTE_EN
        Sample.objects.filter(pk=sample.pk).update(**changes)
        issue = Issue.objects.filter(transfer_id=ISSUE_12, status__in=('open', 'checking')).first()
        if issue is not None:
            if not issue.decision.strip(): issue.decision = DECISION_12
            issue.status = 'decided'
            issue.action_observation = 'done'
            issue.action_photo = issue.action_photo or 'needed'
            issue.save()
    issue = Issue.objects.filter(transfer_id=ISSUE_14, status__in=('open', 'checking')).first()
    if issue is not None:
        if not issue.decision.strip(): issue.decision = DECISION_14
        issue.status = 'rejected'
        issue.priority = 3
        issue.save()


class Migration(migrations.Migration):
    dependencies = [('observations', '0137_goniodoridella_romblon_reviews')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
