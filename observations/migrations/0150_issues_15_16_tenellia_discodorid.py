"""Owner's decisions (09/12/2026):
- #15 Tenellia sp. (17, 18, 29, 34, 39, 65, 71, 81): WoRMS accepts Tenellia (Trinchesiidae) and the 3rd edition of
  Gosliner, Valdés & Behrens still names all eight Tenellia sp.; Korshunova et al. (2017) moved described species
  only -- rejected, nothing changes.
- #16 Haminoeid sp. 2 is the book's own name (3rd ed. pp. 406-407, no genus given) and stays. "Discodorid sp. A"
  (#218, Anilao 2025) was the very photo of #6 Jorunna cf. sp. 8 (Romblon 2026) under another label: #218 is deleted
  (soft delete), its card is removed and its address redirects to the Jorunna cf. sp. 8 card
  (historical_species_redirects.json); Discodorid sp. A stays in the catalogue -- fixed.
Safe in both environments, done once."""
from datetime import date

from django.db import migrations
from django.utils import timezone

ISSUE_15 = '2d472ba0-a578-5f43-9304-ec59c9e99741'
ISSUE_16 = 'ef98afbb-3e10-58eb-996f-9fd66825db3a'
SAMPLE_218 = 'becdf5ed-656d-4af6-b0ef-54e91f14e486'
CARD = 'discodorid-sp-phillipines-indo-pacific-south-china-sea'
DECISION_15 = ('נדחתה (09/12/2026): WoRMS מקבל את Tenellia (משפחת Trinchesiidae), ובמהדורה השלישית של Gosliner, Valdés '
               'ו־Behrens כל שמונת המינים עדיין Tenellia sp.; Korshunova et al. (2017) העבירו לסוגים אחרים רק מינים '
               'מתוארים. אין שינוי.')
DECISION_16 = ("הוחלט (09/12/2026): Haminoeid sp. 2 הוא שם הספר עצמו (מהדורה 3, עמ' 406-407, בלי סוג) ונשאר. "
               "התמונה של Discodorid sp. A (#218, אנילאו 2025) היא אותה תמונה של #6, Jorunna cf. sp. 8 (רומבלון 2026), "
               "בכיתוב אחר: #218 נמחקה, הכרטיס שלה הוסר והכתובת שלו מפנה לכרטיס Jorunna cf. sp. 8. Discodorid sp. A "
               "נשאר בקטלוג. בוצע במיגרציה 0150.")


def forwards(apps, schema_editor):
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    sample = Sample.objects.filter(transfer_id=SAMPLE_218, deleted_at__isnull=True).first()
    if sample is not None:
        Sample.objects.filter(pk=sample.pk).update(deleted_at=timezone.now(), updated_at=timezone.now())
        if not Sample.objects.filter(species_id=sample.species_id, deleted_at__isnull=True).exists():
            SpeciesArea.objects.filter(slug=CARD, species_id=sample.species_id).delete()
    for transfer_id, status, text in ((ISSUE_15, 'rejected', DECISION_15), (ISSUE_16, 'fixed', DECISION_16)):
        issue = Issue.objects.filter(transfer_id=transfer_id, status__in=('open', 'checking', 'decided')).first()
        if issue is None:
            continue
        if text not in issue.decision: issue.decision = (issue.decision.strip() + '\n' + text).strip()
        issue.status = status
        if status == 'fixed':
            issue.fixed_on = issue.fixed_on or date.today()
            issue.action_delete = 'done'
        issue.save()


class Migration(migrations.Migration):
    dependencies = [('observations', '0149_elysia_grandifolia_pacific_marginata')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
