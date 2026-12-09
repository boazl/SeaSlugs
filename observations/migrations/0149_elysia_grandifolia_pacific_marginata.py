"""Owner's decision (09/12/2026), issue #13: Elysia grandifolia (Sri Lanka; Indian Ocean, Red Sea, the Lessepsian
population of the Mediterranean) was filed for two Pacific observations. Gosliner, Valdés & Behrens (3rd ed. p. 476,
2nd ed. p. 416) call the Pacific green Bryopsis-feeding form with black spots and orange-and-black parapodial margins
Elysia marginata (Pease, 1871), a complex of four cryptic species (Krug et al. 2013); E. grandifolia is not in the book.
- #151 (Anilao, Philippines) becomes Elysia marginata, in place (same row and transfer id);
- #556 (Atauro, Timor-Leste) becomes Elysia cf. marginata (white spots, the black marginal line hardly visible).
Their two cards take the new species in place and an address after the new name; the old addresses redirect for good
(historical_species_redirects.json). Elysia grandifolia stays in the catalogue (the Mediterranean data). The issue is
fixed; the two photo labels remain to change. Safe in both environments, done once."""
from datetime import date

from django.db import migrations

ISSUE_13 = '71825ccf-2f42-56cb-8bff-ca8b288d4632'
SAMPLES = {'4f7270ae-2961-4762-87f3-ff5c43dc1596': '',      # #151 Anilao
           'cfbb23a6-81f5-4585-a72f-eb6aea40a3c4': 'cf.'}   # #556 Timor
RENAMES = [('elysia-grandifolia-phillipines-indo-pacific-south-china-sea',
            'elysia-marginata-phillipines-indo-pacific-south-china-sea'),
           ('elysia-grandifolia-timor-leste-timor-sea', 'elysia-marginata-timor-leste-timor-sea')]
NOTE_HE = ('זיהוי לא ודאי (cf.): נקודות לבנות ושוליים כתומים, והקו השחור בשולי הכנפיים כמעט אינו נראה – '
           'Elysia marginata הוא קומפלקס של ארבעה מינים נסתרים (Krug et al. 2013).')
NOTE_EN = ('Uncertain identification (cf.): white spots and orange margins, the black marginal line hardly visible -- '
           'Elysia marginata is a complex of four cryptic species (Krug et al. 2013).')
DECISION = ("הוחלט (09/12/2026): במגדיר של Gosliner, Valdés ו־Behrens (מהדורה 3, עמ' 476; מהדורה 2, עמ' 416) הצורה "
            "הפסיפית – ירוקה עם נקודות שחורות ושוליים כתומים ושחורים, על Bryopsis – היא Elysia marginata (Pease, 1871), "
            "קומפלקס של ארבעה מינים נסתרים (Krug et al. 2013); E. grandifolia אינו מופיע בספר, ותפוצתו האוקיינוס ההודי, "
            "ים סוף והים התיכון. #151 (אנילאו) הוא Elysia marginata, ו־#556 (טימור) הוא Elysia cf. marginata. הכתובות "
            "הישנות מפנות לכרטיסים החדשים. Elysia grandifolia נשאר בקטלוג. בוצע במיגרציה 0149. נותר: הכיתובים בתמונות.")
RESEARCH = 'https://pmc.ncbi.nlm.nih.gov/articles/PMC3788053'


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    grandifolia = Species.objects.filter(scientific_name='Elysia grandifolia').first()
    marginata = Species.objects.filter(scientific_name='Elysia marginata').first()
    if grandifolia is None or marginata is None:
        return
    for transfer_id, qualifier in SAMPLES.items():
        sample = Sample.objects.filter(transfer_id=transfer_id, species_id=grandifolia.pk).first()
        if sample is None:
            continue
        changes = dict(species_id=marginata.pk, identification_qualifier=qualifier,
                       genus=marginata.genus or sample.genus, family=marginata.family or sample.family,
                       order=marginata.order or sample.order)
        if qualifier and not sample.note_he.strip(): changes['note_he'] = NOTE_HE
        if qualifier and not sample.note_en.strip(): changes['note_en'] = NOTE_EN
        Sample.objects.filter(pk=sample.pk).update(**changes)
    for old, new in RENAMES:
        area = SpeciesArea.objects.filter(slug=old, species_id=grandifolia.pk).first()
        if area is None:
            continue
        if Sample.objects.filter(species_id=grandifolia.pk, deleted_at__isnull=True, trip__country_id=area.country_id,
                                 trip__region__sea_id=area.sea_id).exists():
            continue                                  # another grandifolia observation still holds this card
        if SpeciesArea.objects.filter(species_id=marginata.pk, country_id=area.country_id, sea_id=area.sea_id,
                                      undetermined_variant=area.undetermined_variant).exists():
            area.delete(); continue                   # a marginata card is already there
        slug = new if not SpeciesArea.objects.filter(slug=new).exists() else area.slug
        SpeciesArea.objects.filter(pk=area.pk).update(species_id=marginata.pk, slug=slug)
    issue = Issue.objects.filter(transfer_id=ISSUE_13, status__in=('open', 'checking', 'decided')).first()
    if issue is not None:
        if DECISION not in issue.decision: issue.decision = (issue.decision.strip() + '\n' + DECISION).strip()
        issue.status = 'fixed'; issue.fixed_on = issue.fixed_on or date.today()
        issue.corrected_species_id = marginata.pk
        issue.research_link = issue.research_link or RESEARCH
        issue.action_observation = 'done'; issue.action_photo = issue.action_photo or 'needed'
        issue.save()


class Migration(migrations.Migration):
    dependencies = [('observations', '0148_observation_taxon_text_follows_species')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
