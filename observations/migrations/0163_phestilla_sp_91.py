"""Owner's decision (28/12/2026): the Romblon observation #142, filed as Tenellia sp. 81 (2nd edition of Gosliner,
Valdés & Behrens, p. 299; Tenellia sp. 91 in the 3rd edition, pp. 344-345, the same photograph), is "Phestilla sp. 91":
it lives on, and feeds on, the stony coral Gardineroseris planulata, like the coral-eating Phestilla. The number is the
3rd edition's; its source line reads "Source: Gosliner, Valdés & Behrens, 2026, as Tenellia sp. 91" (Species.
source_display adds "as <name>" from the species' name in the source publication when it differs).
The catalogue gets Phestilla sp. 91 (3rd edition as its source, both editions' names and pages as its publication
names). The observation moves in place (same row and transfer id) to a new Phestilla sp. 91 card in the area; the
emptied Tenellia sp. 81 card is deleted and its URL redirects there (historical_species_redirects.json). Tenellia sp. 81
stays in the catalogue. Issue #32 gets the decision. Photo label to fix: "Phestilla sp. 91" / "Source: Gosliner, Valdés
& Behrens, 2026, as Tenellia sp. 91". Safe in both environments, done once."""
import importlib

from django.db import migrations

SAMPLE = 'e82f5625-10aa-40b8-8e93-37cfdba068f6'
ISSUE_32 = '7cfcf94a-9c73-52bd-af84-261ecf3d6679'
OLD_NAME, NEW_NAME = 'Tenellia sp. 81', 'Phestilla sp. 91'
OLD_PREFIX, NEW_PREFIX = 'tenellia-sp-81-', 'phestilla-sp-91-'
NSSI3 = 'NSSI-3 Gosliner, Valdés & Behrens, 2026'
BOOK2, BOOK3 = 'nssi-2-gosliner-valdes-behrens-2018', 'nssi-3-gosliner-valdes-behrens-2026'
PUBLICATION_NAMES = ((BOOK2, 'Tenellia sp. 81', '299'), (BOOK3, 'Tenellia sp. 91', '344-345'))
SOURCES = ('https://www.marinespecies.org/aphia.php?p=taxdetails&id=390813\n'
           'Gosliner, T. M., Valdés, Á. & Behrens, D. W. (2026). Nudibranch & Sea Slug Identification – Indo-Pacific, 3rd ed. '
           'New World Publications.\n'
           'Gosliner, T. M., Valdés, Á. & Behrens, D. W. (2018). Nudibranch & Sea Slug Identification – Indo-Pacific, 2nd ed. '
           'New World Publications.')
TEXTS = dict(
    description_he=('מין שטרם תואר רשמית, המופיע בספר ההגדרה של Gosliner, Valdés ו־Behrens בשם Tenellia sp. 91 (מהדורה 3, '
                    '2026) ו־Tenellia sp. 81 (מהדורה 2, 2018). באתר הוא משויך לסוג Phestilla (משפחת Trinchesiidae): הוא חי '
                    'על אלמוג אבן וניזון ממנו, כמו מיני Phestilla האוכלים אלמוגים.'),
    description_en=('An undescribed species, listed as Tenellia sp. 91 in Gosliner, Valdés & Behrens, Nudibranch & Sea Slug '
                    'Identification – Indo-Pacific (3rd ed., 2026; Tenellia sp. 81 in the 2nd ed., 2018). The site places '
                    'it in Phestilla (Trinchesiidae): it lives on, and feeds on, a stony coral, like the coral-eating '
                    'Phestilla species.'),
    food='האלמוג Gardineroseris planulata.', food_en='The stony coral Gardineroseris planulata.')
DECISION = ('הוחלט (28/12/2026): התצפית #142 (רומבלון) היא Phestilla sp. 91 – חיה וניזונה על האלמוג Gardineroseris '
            'planulata, כמו מיני Phestilla. המספר של המהדורה השלישית; שורת המקור: "Source: Gosliner, Valdés & Behrens, '
            '2026, as Tenellia sp. 91". הכתובת הישנה מפנה לכרטיס החדש. Tenellia sp. 81 נשאר בקטלוג. בוצע במיגרציה 0163. '
            'נותר: הכיתוב בתמונה.')


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Article = apps.get_model('observations', 'Article')
    PublicationName = apps.get_model('observations', 'SpeciesPublicationName')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    sample = Sample.objects.filter(transfer_id=SAMPLE, species__scientific_name=OLD_NAME).first()
    if sample is None:
        return
    old_sp = Species.objects.get(pk=sample.species_id)
    sp = Species.objects.filter(scientific_name=NEW_NAME).first()
    if sp is None:
        sp = Species.objects.create(
            scientific_name=NEW_NAME, genus='Phestilla', species='sp. 91', name_source=NSSI3, sources=SOURCES,
            order=old_sp.order, superfamily=old_sp.superfamily, family=old_sp.family,
            phylogenetic_order=old_sp.phylogenetic_order,
            identification_he=old_sp.identification_he, identification_en=old_sp.identification_en, **TEXTS)
    for slug, name, pages in PUBLICATION_NAMES:
        article = Article.objects.filter(slug=slug).first()
        if article is not None:
            sp.articles.add(article)
            PublicationName.objects.get_or_create(species=sp, article=article, defaults={'name': name, 'pages': pages})
    old = sample.species_id
    Sample.objects.filter(pk=sample.pk).update(species_id=sp.pk)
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
    issue = Issue.objects.filter(transfer_id=ISSUE_32).first()
    if issue is not None and '0163' not in (issue.decision or ''):
        Issue.objects.filter(pk=issue.pk).update(decision=f'{issue.decision}\n{DECISION}'.strip(), corrected_name=NEW_NAME)
    importlib.import_module('observations.migrations.0071_defining_samples_one_level_below').fix(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('observations', '0162_spotter_group')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
