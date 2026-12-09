"""Owner's decision (09/12/2026), issue #49 ("no author for the numbered sp. species"): every numbered "sp." card
already shows its source line ("Source: Authors, Year", Species.source_display from name_source), so the issue is
fixed. A species that keeps its 2nd-edition number keeps the 2nd edition (2018) as its source -- also the 15 whose
number is the same in the 3rd edition. Phyllidiella sp. 2 loses the stray author (the source, not an authority) that
was typed into its author fields. Safe in both environments, done once."""
import unicodedata
from datetime import date

from django.db import migrations

ISSUE_49 = 'db1a8d89-9e2e-5062-92fa-0474146abe9d'
STRAY = 'Gosliner, Valdés & Behrens, 2018'
DECISION = ('הוחלט (09/12/2026): בכל כרטיסי ה-sp. הממוספרים מוצגת שורת המקור ("Source: מחברים, שנה") לפי מקור השם, ולכן '
            'אין צורך במחבר. מין ששומר את המספר של המהדורה השנייה שומר גם את המקור שלה (2018) – גם 15 המינים שהמספר '
            'שלהם זהה במהדורה השלישית. נמחק המחבר שנרשם בטעות ל-Phyllidiella sp. 2. בוצע במיגרציה 0151.')


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    for species in Species.objects.filter(scientific_name='Phyllidiella sp. 2'):
        # the text may be stored decomposed ("e" + a combining accent): compare in one Unicode form
        stray = [field for field in ('author', 'formatted_author')
                 if unicodedata.normalize('NFC', getattr(species, field) or '').strip() == STRAY]
        if stray:
            Species.objects.filter(pk=species.pk).update(**{field: '' for field in stray})
    issue = Issue.objects.filter(transfer_id=ISSUE_49, status__in=('open', 'checking', 'decided')).first()
    if issue is not None:
        if DECISION not in issue.decision: issue.decision = (issue.decision.strip() + '\n' + DECISION).strip()
        issue.status = 'fixed'; issue.fixed_on = issue.fixed_on or date.today(); issue.action_catalog = 'done'
        issue.save()


class Migration(migrations.Migration):
    dependencies = [('observations', '0150_issues_15_16_tenellia_discodorid')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
