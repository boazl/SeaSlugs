"""Owner's decisions (09/12/2026), task #88 (2nd-edition species with no 3rd-edition name yet):
- Coryphellina sp. 1 (#513, Papua New Guinea 1998): compared with the 3rd edition (pp. 310-311), it is Coryphellina
  flamma Ekimova, Deart, Antokhina, Mikhlina & Schepetov, 2022 (Papua New Guinea), not the 3rd edition's Coryphellina
  sp. 1 (orange rhinophores, Vietnam and the Philippines). #513 becomes C. flamma in place (same row and transfer id);
  its card takes the species and an address after the new name, the old address redirects for good
  (historical_species_redirects.json); Coryphellina sp. 1 stays in the catalogue.
- Thuridilla sp. 7 is named after Martín-Hervás et al. (2021), not after the book, and stays so.
The task is closed (the rest was done in 0144 and 0147). The photo label remains to change. Safe in both environments,
done once."""
from datetime import date

from django.db import migrations

TASK_88 = '89d293d7-2671-58b2-ac2d-867ee0918b07'
SAMPLE_513 = '4594b056-bb17-4971-a78b-9d019b6aad8b'
OLD, NEW = ('coryphellina-sp-1-papua-new-guinea-png-pacific-ocen-bismarck-sea',
            'coryphellina-flamma-papua-new-guinea-png-pacific-ocen-bismarck-sea')
DECISION = ("הוחלט (09/12/2026), המשימה הושלמה: Coryphellina sp. 1 (#513, פפואה גינאה החדשה 1998) הוא לפי ההשוואה למהדורה "
            "השלישית (עמ' 310-311) Coryphellina flamma Ekimova, Deart, Antokhina, Mikhlina & Schepetov, 2022, ולא "
            "Coryphellina sp. 1 של המהדורה (מחושים כתומים, וייטנאם והפיליפינים); התצפית הועברה אליו במקום והכתובת הישנה "
            "מפנה לכרטיס החדש. Thuridilla sp. 7 מוגדר לפי Martín-Hervás et al. (2021) ונשאר כך. Aegires sp. 7 = Aegires "
            "sp. 12 ו-Tritonia sp. 3 = Marioniopsis sp. 23 (0147); Atagema sp. 13, Sakuraeolis sp. 1 ו-Stiliger sp. 1 "
            "(0144). בוצע במיגרציה 0152. נותר: הכיתוב בתמונה של #513.")


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    old_sp = Species.objects.filter(scientific_name='Coryphellina sp. 1').first()
    flamma = Species.objects.filter(scientific_name='Coryphellina flamma').first()
    if old_sp is not None and flamma is not None:
        sample = Sample.objects.filter(transfer_id=SAMPLE_513, species_id=old_sp.pk).first()
        if sample is not None:
            Sample.objects.filter(pk=sample.pk).update(species_id=flamma.pk, identification_qualifier='',
                                                       genus=flamma.genus or sample.genus,
                                                       family=flamma.family or sample.family,
                                                       order=flamma.order or sample.order)
        area = SpeciesArea.objects.filter(slug=OLD, species_id=old_sp.pk).first()
        if area is not None and not Sample.objects.filter(species_id=old_sp.pk, deleted_at__isnull=True,
                                                          trip__country_id=area.country_id,
                                                          trip__region__sea_id=area.sea_id).exists():
            if SpeciesArea.objects.filter(species_id=flamma.pk, country_id=area.country_id, sea_id=area.sea_id,
                                          undetermined_variant=area.undetermined_variant).exists():
                area.delete()
            else:
                slug = NEW if not SpeciesArea.objects.filter(slug=NEW).exists() else area.slug
                SpeciesArea.objects.filter(pk=area.pk).update(species_id=flamma.pk, slug=slug)
    task = Issue.objects.filter(transfer_id=TASK_88, status__in=('open', 'checking', 'decided')).first()
    if task is not None:
        if DECISION not in task.decision: task.decision = (task.decision.strip() + '\n' + DECISION).strip()
        task.status = 'fixed'; task.fixed_on = task.fixed_on or date.today()
        task.action_observation = 'done'; task.action_photo = task.action_photo or 'needed'
        task.save()


class Migration(migrations.Migration):
    dependencies = [('observations', '0151_issue_49_numbered_species_sources')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
