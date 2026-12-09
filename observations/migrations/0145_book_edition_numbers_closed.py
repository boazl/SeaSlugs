"""Owner's decision (09/12/2026): a species that the 3rd edition of Gosliner, Valdés & Behrens renumbers within the
same genus keeps its 2nd-edition number (the site's rule since 0122); the 3rd edition's name and pages are kept as its
name in that publication ("שם המין בפרסומים"), so nothing else changes -- no rename, card, address or photo label.
Issues #17, #18, #20-#25, #30-#32 (the 3rd-edition name is already recorded; #30's photo, Tiran, is the book's
Red Sea animal: 2nd-ed. Phyllidiella sp. 2 = 3rd-ed. sp. 5) and #29 (Phyllidia sp. 1 = 3rd-ed. Phyllidia sp. 2,
pp. 236-237, recorded here) are fixed; #41 (Samla sp. 4: no observation on the site, the match by description only) is
rejected. Safe in both environments, done once."""
from datetime import date

from django.db import migrations

FIXED = {17: '838244d9-9fa1-5071-81ea-fa6ead300e7c', 18: '268be2e5-5055-5e41-b277-2f745e2198ac',
         20: 'e39d7485-0bf2-5754-959c-758eccbe6b10', 21: 'eaa8ef82-6858-5822-8270-0e6da5008e44',
         22: 'd4e0c3fc-efb3-52e9-9207-e795c2820c5e', 23: '6c0fee50-5a1a-5800-a038-cb3993f48df3',
         24: '8bce43aa-afbf-5a7c-8c78-d0016d4ac611', 25: 'ffaeefcf-ce1e-5044-ba45-94bd8bca9890',
         29: 'd8b21a55-16ec-5be0-b36b-81013a11ce1f', 30: '7c994447-7c0c-5c86-bd75-d45fcc9defb1',
         31: 'd644172e-78e9-59a4-a577-dfcbbc0bc27e', 32: '7cfcf94a-9c73-52bd-af84-261ecf3d6679'}
REJECTED = {41: 'e2e8f7fd-79b5-5adf-b065-8f867d1f3560'}
NSSI3 = 'nssi-3-gosliner-valdes-behrens-2026'
DECISION = ('הוחלט (09/12/2026): שינוי מספור באותו סוג – נשאר המספר של המהדורה השנייה; השם והעמודים במהדורה השלישית '
            'רשומים בשמות המין בפרסומים. אין שינוי בשם, בכרטיס או בכיתוב. בוצע במיגרציה 0145.')
NOTE_30 = ('נבדקה התמונה (#414, מייצרי טיראן): רשת קווים שחורים וקבוצות פקעות לבנות, ים סוף – Phyllidiella sp. 2 של '
           'המהדורה השנייה, שהוא sp. 5 במהדורה השלישית (אותה תמונה מערב הסעודית).')
DECISION_41 = ('נדחתה (09/12/2026): ל-Samla sp. 4 אין תצפית באתר, וההתאמה ל-Samla sp. 1 של המהדורה השלישית היא לפי '
               'התיאור בלבד.')


def _close(issue, status, text):
    if text not in issue.decision:
        issue.decision = (issue.decision.strip() + '\n' + text).strip()
    issue.status = status
    if status == 'fixed':
        issue.action_catalog = 'done'
        if not issue.fixed_on: issue.fixed_on = date.today()
    issue.save()


def forwards(apps, schema_editor):
    Issue = apps.get_model('observations', 'IdentificationIssue')
    Species = apps.get_model('observations', 'Species')
    Article = apps.get_model('observations', 'Article')
    Names = apps.get_model('observations', 'SpeciesPublicationName')
    book = Article.objects.filter(slug=NSSI3).first()
    phyllidia = Species.objects.filter(scientific_name='Phyllidia sp. 1').first()
    if book is not None and phyllidia is not None and not Names.objects.filter(species=phyllidia, article=book).exists():
        Names.objects.create(species=phyllidia, article=book, name='Phyllidia sp. 2', pages='236-237')
        book.species.add(phyllidia)
    for number, transfer_id in FIXED.items():
        issue = Issue.objects.filter(transfer_id=transfer_id, status__in=('open', 'checking', 'decided')).first()
        if issue is not None:
            _close(issue, 'fixed', DECISION + ('\n' + NOTE_30 if number == 30 else ''))
    for number, transfer_id in REJECTED.items():
        issue = Issue.objects.filter(transfer_id=transfer_id, status__in=('open', 'checking', 'decided')).first()
        if issue is not None:
            _close(issue, 'rejected', DECISION_41)


class Migration(migrations.Migration):
    dependencies = [('observations', '0144_issues_42_to_48_and_goniodoridella_text')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
