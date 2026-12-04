"""Owner's decisions on the Romblon Goniodoridella observations (the G. savignyi complex -- Paz-Sedano et al. 2023) and
on issue #11:
- #65 stays Goniodoridella geminae.
- #66 (until now "Goniodoridella cf. savignyi", issue #10) becomes Goniodoridella sp.: its rhinophores are entirely
  white, which fits none of the described species of the complex. It gets a card of its own in the area.
- #67, filed as Goniodoridella unidonta, looks more like G. savignyi, which also fits the distribution better: it moves
  in place (same row and transfer id) to G. savignyi and takes over that card; the emptied G. unidonta card is deleted
  and its URL redirects there (historical_species_redirects.json). G. unidonta stays in the catalogue.
- Issue #11: the Timor-Leste observation #553 stays Hypselodoris melanesica -- the report is rejected.
Photo labels to fix: #66 "Goniodoridella sp.", #67 "Goniodoridella savignyi (Pruvot-Fol, 1933)".
Safe in both environments, done once."""
import importlib

from django.db import migrations
from django.utils.text import slugify

SAMPLE_66 = 'cdc22204-5e2e-4855-a959-d511dae4ab1b'
SAMPLE_67 = '3fc2f249-f6bd-4790-ba97-e520eee26c7d'
ISSUE_10 = '9276cf08-a237-5697-a825-a27d38922d0c'
ISSUE_11 = '83cf29a2-1e34-5536-99c9-e7ced1cce64c'
OLD_NOTE_START = 'זיהוי לא ודאי (cf.): G. savignyi'
NOTE_HE = ('הרינופורים לבנים לגמרי, ולכן התצפית אינה מתאימה לאף אחד מהמינים המתוארים במכלול Goniodoridella savignyi '
           '(Paz-Sedano ושותפים, 2023).')
NOTE_EN = ('The rhinophores are entirely white, so the observation fits none of the described species of the '
           'Goniodoridella savignyi complex (Paz-Sedano et al., 2023).')
DECISION_10 = ("עדכון (29/11/2026): #66 הפכה ל-Goniodoridella sp. – הרינופורים לבנים לגמרי. #67 (שהוגדרה G. unidonta) "
               "הועברה ל-G. savignyi, שמתאים גם לתפוצה; #65 נשארת G. geminae. בוצע במיגרציה 0137. נותר: הכיתוב בתמונות – "
               "#66 'Goniodoridella sp.', #67 'Goniodoridella savignyi (Pruvot-Fol, 1933)'.")
DECISION_11 = "הוחלט (29/11/2026): התצפית #553 נשארת Hypselodoris melanesica – הדיווח נדחה. בוצע במיגרציה 0137."


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    changed = False
    savignyi = Species.objects.filter(scientific_name='Goniodoridella savignyi').first()
    s66 = Sample.objects.filter(transfer_id=SAMPLE_66, species__scientific_name='Goniodoridella savignyi').first()
    s67 = Sample.objects.filter(transfer_id=SAMPLE_67, species__scientific_name='Goniodoridella unidonta').first()
    if savignyi is not None and s66 is not None:
        sp = Species.objects.filter(scientific_name='Goniodoridella sp.').first()
        if sp is None:
            sp = Species.objects.create(scientific_name='Goniodoridella sp.', genus='Goniodoridella', species='sp.',
                                        order=savignyi.order, superfamily=savignyi.superfamily, family=savignyi.family,
                                        phylogenetic_order=savignyi.phylogenetic_order)
        changes = {'species_id': sp.pk, 'identification_qualifier': ''}
        if not s66.note_he.strip() or s66.note_he.startswith(OLD_NOTE_START): changes['note_he'] = NOTE_HE
        if not s66.note_en.strip() or s66.note_en.startswith('Uncertain identification (cf.)'): changes['note_en'] = NOTE_EN
        Sample.objects.filter(pk=s66.pk).update(**changes)
        area = SpeciesArea.objects.filter(species_id=savignyi.pk, slug__startswith='goniodoridella-savignyi-').first()
        if area is not None and not SpeciesArea.objects.filter(
                species_id=sp.pk, country_id=area.country_id, sea_id=area.sea_id, undetermined_variant='').exists():
            base = 'goniodoridella-sp-' + area.slug[len('goniodoridella-savignyi-'):]
            slug, n = base, 2
            while SpeciesArea.objects.filter(slug=slug).exists(): slug, n = f'{base}-{n}', n + 1
            SpeciesArea.objects.create(species_id=sp.pk, country_id=area.country_id, sea_id=area.sea_id,
                                       undetermined_variant='', slug=slug, defining_sample_id=s66.pk)
        changed = True
    if savignyi is not None and s67 is not None:
        old = s67.species_id
        Sample.objects.filter(pk=s67.pk).update(species_id=savignyi.pk, identification_qualifier='')
        area = SpeciesArea.objects.filter(species_id=old, slug__startswith='goniodoridella-unidonta-').first()
        if area is not None and not Sample.objects.filter(species_id=old, deleted_at__isnull=True).exists():
            if SpeciesArea.objects.filter(species_id=savignyi.pk, country_id=area.country_id, sea_id=area.sea_id,
                                          undetermined_variant=area.undetermined_variant).exists():
                area.delete()
            else:
                SpeciesArea.objects.filter(pk=area.pk).update(species_id=savignyi.pk)
        changed = True
    issue = Issue.objects.filter(transfer_id=ISSUE_10).first()
    if issue is not None and changed and 'מיגרציה 0137' not in issue.decision:
        issue.decision = (issue.decision.strip() + '\n' + DECISION_10).strip()
        issue.status = 'decided'
        issue.action_observation = 'done'
        issue.action_photo = 'needed'
        issue.save()
    issue = Issue.objects.filter(transfer_id=ISSUE_11, status__in=('open', 'checking')).first()
    if issue is not None:
        if not issue.decision.strip(): issue.decision = DECISION_11
        issue.status = 'rejected'
        issue.save()
    if changed:
        importlib.import_module('observations.migrations.0071_defining_samples_one_level_below').fix(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('observations', '0136_phyllidia_502_juvenile')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
