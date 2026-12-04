"""Owner's decision (29/11/2026): the Romblon observation #7, filed as Atagema sp. 13 (a 2nd-edition species dropped from
the 3rd edition), is "Jorunna cf. sp. 9" of Gosliner, Valdés & Behrens (3rd ed., pp. 68-69; the same number in the 2nd
edition, p. 121): a translucent whitish-grey, densely fuzzy dorid (caryophyllidia) without Atagema's network of ridges;
cf. because it is greyer than the book's animal and was not inside a pink sponge. The catalogue gets Jorunna sp. 9 (3rd
edition as its source). The observation moves in place (same row and transfer id) to a new Jorunna sp. 9 card in the
area; the emptied Atagema sp. 13 card is deleted and its URL redirects there (historical_species_redirects.json).
Atagema sp. 13 stays in the catalogue. Photo label to fix: "Jorunna cf. sp. 9" / "Source: Gosliner, Valdés & Behrens,
2026". Safe in both environments, done once."""

import importlib

from django.db import migrations

SAMPLE = '6ba228e9-c2ad-4cb3-b83d-dc9eb72d1f1c'
OLD_PREFIX = 'atagema-sp-13-'
NEW_PREFIX = 'jorunna-sp-9-'
NSSI3 = 'NSSI-3 Gosliner, Valdés & Behrens, 2026'
SOURCES = ('https://www.marinespecies.org/aphia.php?p=taxdetails&id=138098\n'
           'Gosliner, T. M., Valdés, Á. & Behrens, D. W. (2026). Nudibranch & Sea Slug Identification – Indo-Pacific, 3rd ed. '
           'New World Publications.\n'
           'Gosliner, T. M., Valdés, Á. & Behrens, D. W. (2018). Nudibranch & Sea Slug Identification – Indo-Pacific, 2nd ed. '
           'New World Publications.')
TEXTS = dict(
    description_he=('מין שטרם תואר רשמית מהסוג Jorunna (משפחת Discodorididae), המופיע בספר ההגדרה של Gosliner, Valdés '
                    'ו־Behrens בשם Jorunna sp. 9 (מהדורה 3, 2026; ובאותו מספר במהדורה 2, 2018). חשופיות דורידיות עם גב '
                    'קטיפתי, מכוסה בליטות זעירות (קריופילידיה).'),
    description_en=('An undescribed species of Jorunna (Discodorididae), listed as Jorunna sp. 9 in Gosliner, Valdés & '
                    'Behrens, Nudibranch & Sea Slug Identification – Indo-Pacific (3rd ed., 2026; the same number in the 2nd '
                    'ed., 2018). Dorid nudibranchs with a velvety back covered in tiny caryophyllidia.'),
    identification_he=('לבן עד ורוד, עם כמה שקעים אפורים. חי בתוך הצינורות של הספוג הוורוד Kallypilidion ומוסווה בהם היטב. '
                       'דומה ל־Jorunna sp. 8, שהכתמים הלבנים האטומים שלו עגולים יותר. אורך כ־20 מ״מ. פפואה גינאה החדשה '
                       'והפיליפינים, שוניות רדודות בעומק 5-20 מ׳. '
                       '(לפי Gosliner, Valdés & Behrens 2026, מהדורה 3, עמ׳ 68-69; Gosliner, Valdés & Behrens 2018, '
                       'מהדורה 2, עמ׳ 121)'),
    identification_en=('White to pink with several grey depressions. Lives inside the tubes of the pink sponge '
                       'Kallypilidion, where it is very cryptic. Similar to Jorunna sp. 8, which has more circular opaque '
                       'white markings. About 20 mm. Papua New Guinea and the Philippines, shallow reefs at 5-20 m. (after Gosliner, Valdés & Behrens 2026, 3rd ed., pp. 68-69; Gosliner, Valdés '
                       '& Behrens 2018, 2nd ed., p. 121)'),
    food='ספוגים מהסוג Kallypilidion.', food_en='Kallypilidion sponges.')
NOTE_HE = ('זיהוי לא ודאי (cf.): גוף שעיר וצפוף בבליטות זעירות, בלי רשת הרכסים של Atagema – כמו Jorunna sp. 9 (מהדורה 3, '
           'עמ׳ 68); אפורה יותר מהפרט שבספר ולא נמצאה בתוך ספוג ורוד. סומנה בעבר כ־Atagema sp. 13.')
NOTE_EN = ('Uncertain identification (cf.): a densely fuzzy body of tiny caryophyllidia without the network of ridges of '
           'Atagema, as in Jorunna sp. 9 (3rd ed., p. 68); greyer than the animal in the book and not found inside a pink '
           'sponge. Previously filed as Atagema sp. 13.')


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    sample = Sample.objects.filter(transfer_id=SAMPLE, species__scientific_name='Atagema sp. 13').first()
    if sample is None:
        return
    sp = Species.objects.filter(scientific_name='Jorunna sp. 9').first()
    if sp is None:
        model = Species.objects.filter(genus='Jorunna').exclude(family='').first()
        sp = Species.objects.create(
            scientific_name='Jorunna sp. 9', genus='Jorunna', species='sp. 9', name_source=NSSI3,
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
    dependencies = [('observations', '0139_jorunna_cf_sp8')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
