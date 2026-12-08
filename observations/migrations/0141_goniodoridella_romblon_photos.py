"""Owner's decision (08/12/2026), from the re-captioned photos of the Romblon Goniodoridella observations (the G.
savignyi complex), replacing what 0137 did to #66 and #67:
- #67 (filed G. unidonta, moved by 0137 to G. savignyi) is Goniodoridella unidonta again: it moves back in place (same
  row and transfer id) and gets its G. unidonta card back, under the card's original, permanent address (0137's
  redirect of that address is withdrawn).
- #66 (made Goniodoridella sp. by 0137) is Goniodoridella savignyi: its photo was an Anilao 2023 picture (that animal
  gets an observation of its own on the Anilao 2023 trip); it takes the Romblon photo and the G. savignyi card. 0137's
  note on it goes.
- #65 stays G. geminae, as "Goniodoridella cf. geminae", with a note.
The Goniodoridella sp. card stays: the Anilao 2023 observation of Goniodoridella sp. takes it. Issue #10 records the
update. Safe in both environments, done once."""
import importlib

from django.db import migrations

SAMPLE_65 = 'fb8806ad-2c07-45ab-a911-9d30863c99e3'
SAMPLE_66 = 'cdc22204-5e2e-4855-a959-d511dae4ab1b'
SAMPLE_67 = '3fc2f249-f6bd-4790-ba97-e520eee26c7d'
ISSUE_10 = '9276cf08-a237-5697-a825-a27d38922d0c'
OLD_NOTE_HE = 'הרינופורים לבנים לגמרי'
OLD_NOTE_EN = 'The rhinophores are entirely white'
NOTE_65_HE = ('זיהוי לא ודאי (cf.): גוף לבן אטום ופפילות מוארכות כמו ב־G. geminae, אבל בלי הקו הצהוב הבולט באמצע הגב – '
              'רק נקודות כתומות בשוליים. הבחנה ודאית בתוך קבוצת savignyi דורשת רדולה, אנטומיה או DNA '
              '(Paz-Sedano ושותפים, 2023).')
NOTE_65_EN = ('Uncertain identification (cf.): opaque white body and elongate papillae as in G. geminae, but without the '
              'prominent yellow mid-dorsal line -- only orange dots along the margin. Reliable separation within the '
              'savignyi complex requires the radula, anatomy or DNA (Paz-Sedano et al., 2023).')
DECISION = ("עדכון (08/12/2026, החלטת הבעלים לפי התמונות המעודכנות): #67 – Goniodoridella unidonta (חזרה למין המקורי ולכרטיס "
            "שלו); #66 – Goniodoridella savignyi עם תמונת רומבלון (התמונה הקודמת שלה היא מאנילאו 2023 ועוברת לתצפית חדשה, "
            "Goniodoridella sp.); #65 – Goniodoridella cf. geminae. בוצע במיגרציה 0141. הכיתובים בתמונות כבר תוקנו.")


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    names = {n: Species.objects.filter(scientific_name=f'Goniodoridella {n}').first() for n in ('savignyi', 'unidonta', 'geminae')}
    if None in names.values():
        return
    s66 = Sample.objects.filter(transfer_id=SAMPLE_66, species__scientific_name='Goniodoridella sp.').first()
    s67 = Sample.objects.filter(transfer_id=SAMPLE_67, species__scientific_name='Goniodoridella savignyi').first()
    s65 = Sample.objects.filter(transfer_id=SAMPLE_65, species__scientific_name='Goniodoridella geminae',
                                identification_qualifier='').first()
    if s67 is not None:
        Sample.objects.filter(pk=s67.pk).update(species_id=names['unidonta'].pk, identification_qualifier='')
        area = SpeciesArea.objects.filter(species_id=names['savignyi'].pk, slug__startswith='goniodoridella-savignyi-').first()
        if area is not None and not SpeciesArea.objects.filter(
                species_id=names['unidonta'].pk, country_id=area.country_id, sea_id=area.sea_id, undetermined_variant='').exists():
            slug = 'goniodoridella-unidonta-' + area.slug[len('goniodoridella-savignyi-'):]
            if SpeciesArea.objects.filter(slug=slug).exists():
                base, n = slug, 2
                while SpeciesArea.objects.filter(slug=slug).exists(): slug, n = f'{base}-{n}', n + 1
            SpeciesArea.objects.create(species_id=names['unidonta'].pk, country_id=area.country_id, sea_id=area.sea_id,
                                       undetermined_variant='', slug=slug, defining_sample_id=s67.pk)
    if s66 is not None:
        changes = {'species_id': names['savignyi'].pk, 'identification_qualifier': ''}
        if s66.note_he.startswith(OLD_NOTE_HE): changes['note_he'] = ''
        if s66.note_en.startswith(OLD_NOTE_EN): changes['note_en'] = ''
        Sample.objects.filter(pk=s66.pk).update(**changes)
    if s65 is not None:
        changes = {'identification_qualifier': 'cf.'}
        if not s65.note_he.strip(): changes['note_he'] = NOTE_65_HE
        if not s65.note_en.strip(): changes['note_en'] = NOTE_65_EN
        Sample.objects.filter(pk=s65.pk).update(**changes)
    if s65 is None and s66 is None and s67 is None:
        return
    issue = Issue.objects.filter(transfer_id=ISSUE_10).first()
    if issue is not None and 'מיגרציה 0141' not in issue.decision:
        issue.decision = (issue.decision.strip() + '\n' + DECISION).strip()
        issue.status = 'fixed'
        issue.action_observation = 'done'
        issue.action_photo = 'done'
        issue.save()
    importlib.import_module('observations.migrations.0071_defining_samples_one_level_below').fix(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('observations', '0140_jorunna_cf_sp9')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
