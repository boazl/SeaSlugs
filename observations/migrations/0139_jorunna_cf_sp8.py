"""Owner's decision (29/11/2026): the Romblon observation #6, filed as Atagema sp. 12, is "Jorunna cf. sp. 8" of the
3rd edition of Gosliner, Valdés & Behrens (pp. 68-69; the same number in the 2nd edition, p. 121): white to pink, on a
pink sponge -- the Jorunna that prey on Kallypilidion sponges. The catalogue gets Jorunna sp. 8 (3rd edition as its
source). The observation moves in place (same row and transfer id) to a new Jorunna sp. 8 card in the area; the emptied
Atagema sp. 12 card is deleted and its URL redirects there (historical_species_redirects.json). Atagema sp. 12 stays in
the catalogue. Photo label to fix: "Jorunna cf. sp. 8" / "Source: Gosliner, Valdés & Behrens, 2026".
Safe in both environments, done once."""
import importlib

from django.db import migrations

SAMPLE = '2293570a-956f-4db4-b03e-a7ffc4f9eeb7'
OLD_PREFIX = 'atagema-sp-12-'
NEW_PREFIX = 'jorunna-sp-8-'
NSSI3 = 'NSSI-3 Gosliner, Valdés & Behrens, 2026'
SOURCES = ('https://www.marinespecies.org/aphia.php?p=taxdetails&id=138098\n'
           'Gosliner, T. M., Valdés, Á. & Behrens, D. W. (2026). Nudibranch & Sea Slug Identification – Indo-Pacific, 3rd ed. '
           'New World Publications.\n'
           'Gosliner, T. M., Valdés, Á. & Behrens, D. W. (2018). Nudibranch & Sea Slug Identification – Indo-Pacific, 2nd ed. '
           'New World Publications.')
TEXTS = dict(
    description_he=('מין שטרם תואר רשמית מהסוג Jorunna (משפחת Discodorididae), המופיע בספר ההגדרה של Gosliner, Valdés '
                    'ו־Behrens בשם Jorunna sp. 8 (מהדורה 3, 2026; ובאותו מספר במהדורה 2, 2018). חשופיות דורידיות עם גב '
                    'קטיפתי, מכוסה בליטות זעירות (קריופילידיה).'),
    description_en=('An undescribed species of Jorunna (Discodorididae), listed as Jorunna sp. 8 in Gosliner, Valdés & '
                    'Behrens, Nudibranch & Sea Slug Identification – Indo-Pacific (3rd ed., 2026; the same number in the 2nd '
                    'ed., 2018). Dorid nudibranchs with a velvety back covered in tiny caryophyllidia.'),
    identification_he=('לבן עד ורוד, עם כמה שקעים אפורים. דומה ל־Jorunna sp. 9, אך הכתמים הלבנים האטומים עגולים יותר והשיניים '
                       'במגרדת שונות. אורך כ־28 מ״מ. הפיליפינים, עומק כ־25 מ׳; טורף ספוגים מוסווים מהסוג Kallypilidion. '
                       '(לפי Gosliner, Valdés & Behrens 2026, מהדורה 3, עמ׳ 68-69; Gosliner, Valdés & Behrens 2018, '
                       'מהדורה 2, עמ׳ 121)'),
    identification_en=('White to pink with several grey depressions. Similar to Jorunna sp. 9, but with more circular opaque '
                       'white markings and a different radula. About 28 mm. Philippines, 25 m; preys on cryptic '
                       'Kallypilidion sponges. (after Gosliner, Valdés & Behrens 2026, 3rd ed., pp. 68-69; Gosliner, Valdés '
                       '& Behrens 2018, 2nd ed., p. 121)'),
    food='ספוגים מהסוג Kallypilidion.', food_en='Kallypilidion sponges.')
NOTE_HE = ('זיהוי לא ודאי (cf.): לבנה־ורודה ומוסווית על ספוג ורוד, כמו Jorunna sp. 8 (מהדורה 3, עמ׳ 68), שטורף ספוגים '
           'מהסוג Kallypilidion. סומנה בעבר כ־Atagema sp. 12.')
NOTE_EN = ('Uncertain identification (cf.): white to pink and camouflaged on a pink sponge, like Jorunna sp. 8 (3rd ed., '
           'p. 68), which preys on Kallypilidion sponges. Previously filed as Atagema sp. 12.')


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    sample = Sample.objects.filter(transfer_id=SAMPLE, species__scientific_name='Atagema sp. 12').first()
    if sample is None:
        return
    sp = Species.objects.filter(scientific_name='Jorunna sp. 8').first()
    if sp is None:
        model = Species.objects.filter(genus='Jorunna').exclude(family='').first()
        sp = Species.objects.create(
            scientific_name='Jorunna sp. 8', genus='Jorunna', species='sp. 8', name_source=NSSI3,
            reference_author='Gosliner, Valdés & Behrens, 2026', sources=SOURCES,
            order=getattr(model, 'order', 'Nudibranchia'), superfamily=getattr(model, 'superfamily', 'Doridoidea'),
            family=getattr(model, 'family', 'Discodorididae'), phylogenetic_order=getattr(model, 'phylogenetic_order', ''),
            **TEXTS)
    old = sample.species_id
    changes = {'species_id': sp.pk, 'identification_qualifier': 'cf.'}
    if not sample.note_he.strip(): changes['note_he'] = NOTE_HE
    if not sample.note_en.strip(): changes['note_en'] = NOTE_EN
    Sample.objects.filter(pk=sample.pk).update(**changes)
    area = SpeciesArea.objects.filter(species_id=old, slug__startswith=OLD_PREFIX).first()
    if area is not None and not Sample.objects.filter(species_id=old, deleted_at__isnull=True).exists():
        if not SpeciesArea.objects.filter(species_id=sp.pk, country_id=area.country_id, sea_id=area.sea_id,
                                          undetermined_variant=area.undetermined_variant).exists():
            base = NEW_PREFIX + area.slug[len(OLD_PREFIX):]
            slug, n = base, 2
            while SpeciesArea.objects.filter(slug=slug).exists(): slug, n = f'{base}-{n}', n + 1
            SpeciesArea.objects.create(species_id=sp.pk, country_id=area.country_id, sea_id=area.sea_id,
                                       undetermined_variant=area.undetermined_variant, slug=slug, defining_sample_id=sample.pk)
        area.delete()
    importlib.import_module('observations.migrations.0071_defining_samples_one_level_below').fix(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('observations', '0138_tambja_aff_kava_phestilla_rejected')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
