"""Owner's decisions (09/12/2026):
- #42 Atagema sp. 13: left out of the 3rd edition; its only observation (#7) is now Jorunna cf. sp. 9 (0140) -- fixed.
- #43 Haminoea sp. 2: catalogue row only, no observation on the site -- rejected.
- #44 Sakuraeolis sp. 1: the 3rd edition gives that number to another animal (7 mm, peach, p. 366) and leaves out the
  2nd edition's sp. 1; the Romblon juvenile (#245) lacks its brown, white-dotted cerata. #245 becomes "Sakuraeolis sp.
  juv." in place (same row and transfer id) on a new Sakuraeolis sp. card; the emptied Sakuraeolis sp. 1 card is deleted
  and its address redirects (historical_species_redirects.json); Sakuraeolis sp. 1 stays in the catalogue -- fixed.
- #45 Stiliger sp. 1: the same name and animal in the 3rd edition (p. 464), recorded as its name in that publication --
  fixed, nothing else changes.
- #48 Phyllidiella sp. A / sp. B: family Phyllidiidae (Phyllidioidea is the superfamily) -- fixed.
- #88 (task): the three species above are marked as checked.
- The Goniodoridella genus description follows the identification key (10 accepted species, the savignyi complex);
  the genus authority without parentheses. Only while it still holds the old text.
Photo label to fix: #245 "Sakuraeolis sp. juv.". Safe in both environments, done once."""
import importlib
from datetime import date

from django.db import migrations

ISSUES = {42: '15cac9c7-9102-5bdf-a551-34ccba79dd25', 43: '69bbef37-d418-5893-a382-bd982cac6019',
          44: '730d784b-bd9d-5fa0-8bbd-04d8376d7ce3', 45: '69f6f80f-bebc-5432-8bca-7b66d63043bb',
          48: '7fd48153-3196-50b9-b9c0-5547fe1ef041', 88: '89d293d7-2671-58b2-ac2d-867ee0918b07'}
SAMPLE_245 = '77465b4c-0b79-4844-9d0c-c5b36af29528'
OLD_PREFIX, NEW_PREFIX = 'sakuraeolis-sp-1-', 'sakuraeolis-sp-'
NSSI3 = 'nssi-3-gosliner-valdes-behrens-2026'
DECISIONS = {
    42: ('fixed', 'הוחלט (09/12/2026): Atagema sp. 13 הושמט מהמהדורה השלישית. התצפית היחידה שלו באתר (#7) היא עכשיו '
                  'Jorunna cf. sp. 9 (מיגרציה 0140). בוצע במיגרציה 0144.'),
    43: ('rejected', 'נדחתה (09/12/2026): Haminoea sp. 2 הוא שורה בקטלוג בלבד, בלי תצפית באתר; לא נמצא במהדורה השלישית.'),
    44: ('fixed', "הוחלט (09/12/2026): במהדורה השלישית המספר Sakuraeolis sp. 1 שייך לבעל חיים אחר (7 מ״מ, צבע אפרסק, עמ' 366), "
                  "ו-sp. 1 של המהדורה השנייה הושמט. לצעיר מרומבלון (#245) אין הצרבות החומות עם הנקודות הלבנות של sp. 1 – "
                  "הוא Sakuraeolis sp. juv. בוצע במיגרציה 0144. נותר: הכיתוב בתמונה – 'Sakuraeolis sp. juv.'."),
    45: ('fixed', "הוחלט (09/12/2026): Stiliger sp. 1 מופיע במהדורה השלישית באותו שם ובאותה תמונה (עמ' 464); נרשם כשמו "
                  "בפרסום. בוצע במיגרציה 0144."),
    48: ('fixed', 'הוחלט ובוצע במיגרציה 0144: המשפחה של Phyllidiella sp. A ו-sp. B היא Phyllidiidae.'),
}
TASK_NOTE = ('עדכון (09/12/2026, מיגרציה 0144): נבדקו – Atagema sp. 13 (הושמט; התצפית היא Jorunna cf. sp. 9), '
             'Sakuraeolis sp. 1 (הושמט; התצפית היא Sakuraeolis sp. juv.), Stiliger sp. 1 (אותו שם, עמ׳ 464).')
OLD_DESC_HE = 'Goniodoridella (Pruvot-Fol, 1933) הוא סוג מקובל'
OLD_DESC_EN = 'Goniodoridella (Pruvot-Fol, 1933) is an accepted genus'
DESC_HE = ('Goniodoridella Pruvot-Fol, 1933 הוא סוג של חשופיות דוריות זעירות (2–8 מ״מ) במשפחה Goniodorididae. לפי WoRMS יש '
           'בסוג 10 מינים מוכרים. מין הטיפוס, G. savignyi, תואר ממפרץ סואץ, אבל מה שנחשב בעבר למין אחד, מפוזר בכל '
           'האינדו-פסיפיק, הוא מורכב של מינים כמעט זהים – מורכב savignyi: ב־2023 תוארו ממנו G. geminae, G. serrata '
           'ו־G. unidonta, ובמהדורה השלישית של Gosliner, Valdés ו־Behrens מופיעים עוד שלושה מינים מהפיליפינים שטרם תוארו. '
           'G. borealis חי בצפון ים יפן, וחמישה מינים שהועברו מהסוג Okenia חיים באטלנטי, בים התיכון (G. picoensis, גם '
           'בישראל) ובמזרח הפסיפיק. ההבחנה בין מיני המורכב מתצלום קשה, ולעיתים דורשת רדולה, אנטומיה או DNA. כנראה '
           'ניזונים מטחבי־ים (ברייוזואה).')
DESC_EN = ('Goniodoridella Pruvot-Fol, 1933 is a genus of minute dorid nudibranchs (2–8 mm) in the family Goniodorididae. '
           'WoRMS accepts 10 species. The type species, G. savignyi, was described from the Gulf of Suez, but what was long '
           'treated as one species spread across the Indo-Pacific is a complex of near-identical species -- the savignyi '
           'complex: G. geminae, G. serrata and G. unidonta were described from it in 2023, and the 3rd edition of '
           'Gosliner, Valdés & Behrens shows three more, still undescribed, from the Philippines. G. borealis lives in the '
           'northern Sea of Japan, and five species moved from Okenia live in the Atlantic, the Mediterranean (G. '
           'picoensis, also in Israel) and the eastern Pacific. Telling the species of the complex apart from a photo is '
           'hard and may need the radula, anatomy or DNA. They probably feed on bryozoans.')
SOURCES = ['https://www.marinespecies.org/aphia.php?p=taxdetails&id=533841',
           'https://academic.oup.com/mollus/article/89/4/eyad020/7424405']


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    Article = apps.get_model('observations', 'Article')
    Names = apps.get_model('observations', 'SpeciesPublicationName')
    TaxonGenus = apps.get_model('observations', 'TaxonGenus')
    # #44: the Romblon juvenile
    sample = Sample.objects.filter(transfer_id=SAMPLE_245, species__scientific_name='Sakuraeolis sp. 1').first()
    sp = Species.objects.filter(scientific_name='Sakuraeolis sp.').first()
    if sample is not None and sp is not None:
        old = sample.species_id
        Sample.objects.filter(pk=sample.pk).update(species_id=sp.pk, life_stage='juv.', identification_qualifier='')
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
    # #45: the 3rd edition's name of Stiliger sp. 1
    stiliger = Species.objects.filter(scientific_name='Stiliger sp. 1').first()
    book = Article.objects.filter(slug=NSSI3).first()
    if stiliger is not None and book is not None and not Names.objects.filter(species=stiliger, article=book).exists():
        Names.objects.create(species=stiliger, article=book, name='Stiliger sp. 1', pages='464')
        book.species.add(stiliger)
    # #48: the family of Phyllidiella sp. A / sp. B
    Species.objects.filter(scientific_name__in=('Phyllidiella sp. A', 'Phyllidiella sp. B'), family='Phyllidioidea').update(family='Phyllidiidae')
    # the issues
    for number, (status, text) in DECISIONS.items():
        issue = Issue.objects.filter(transfer_id=ISSUES[number], status__in=('open', 'checking', 'decided')).first()
        if issue is None:
            continue
        if text not in issue.decision: issue.decision = (issue.decision.strip() + '\n' + text).strip()
        issue.status = status
        if status == 'fixed':
            if not issue.fixed_on: issue.fixed_on = date.today()
            if number in (44,): issue.action_observation = 'done'; issue.action_photo = issue.action_photo or 'needed'
            if number in (45, 48): issue.action_catalog = 'done'
        issue.save()
    task = Issue.objects.filter(transfer_id=ISSUES[88]).first()
    if task is not None and TASK_NOTE not in task.decision:
        task.decision = (task.decision.strip() + '\n' + TASK_NOTE).strip()
        task.save()
    # the Goniodoridella genus description
    genus = TaxonGenus.objects.filter(name='Goniodoridella').first()
    if genus is not None:
        changes = {}
        if genus.description_he.startswith(OLD_DESC_HE) or not genus.description_he.strip(): changes['description_he'] = DESC_HE
        if genus.description_en.startswith(OLD_DESC_EN) or not genus.description_en.strip(): changes['description_en'] = DESC_EN
        if changes:
            lines = [l for l in genus.sources.splitlines() if l.strip()]
            changes['sources'] = '\n'.join(lines + [s for s in SOURCES if s not in lines])
            TaxonGenus.objects.filter(pk=genus.pk).update(**changes)


class Migration(migrations.Migration):
    dependencies = [('observations', '0143_missing_families_46_47')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
