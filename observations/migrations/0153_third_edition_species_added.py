"""Owner's request (09/12/2026), task #87: the species of the 3rd edition of Gosliner, Valdés & Behrens that WoRMS
accepts and the catalogue lacked are added -- so that an observation of one finds its name, author and taxonomy in the
list. The names were read from the book's species headers (OCR), each checked in WoRMS (2026-12-09): a name the book
uses that WoRMS treats as a synonym was resolved to its accepted name, already in the catalogue in every case but the
pteropod Creseis clava (accepted: Creseis acicula). Two names that WoRMS holds as "taxon inquirendum" (Hypselodoris
versicolor, Trinchesia acinosa) and a few OCR names with no WoRMS match were left out. New families get their taxonomy
rows (pteropods in Pteropoda, Pseudunela and Strubellia in Acochlidiacea, Hantazuidae in Nudibranchia, Aeolidioidea),
and every new genus a genus row (also Launsina, renamed into in 0146 without one). Catalogue rows only: no card, page or
count changes. Existing rows are never touched. Safe in both environments, done once."""
from datetime import date

from django.db import migrations

TASK_87 = '017763e9-9b60-538a-81d1-8e99b65eaab8'
WORMS = 'https://www.marinespecies.org/aphia.php?p=taxdetails&id={}'
BOOK = ('Gosliner, T. M., Valdés, Á. & Behrens, D. W. (2026). Nudibranch & Sea Slug Identification – Indo-Pacific, '
        '3rd ed. New World Publications.')
# (accepted name, WoRMS authority, original genus, family, AphiaID)
SPECIES = [
    ('Cavolinia tridentata', '(Forsskål, 1775)', 'Anomia', 'Cavoliniidae', 139030),
    ('Cavolinia uncinata', "(A. d'Orbigny, 1835)", 'Hyalaea', 'Cavoliniidae', 139031),
    ('Clio pyramidata', 'Linnaeus, 1767', 'Clio', 'Cliidae', 139033),
    ('Corolla spectabilis', 'Dall, 1871', 'Corolla', 'Cymbuliidae', 139492),
    ('Creseis acicula', '(Rang, 1828)', 'Cleodora', 'Creseidae', 139034),
    ('Cuvierina columnella', '(Rang, 1827)', 'Cuvieria', 'Cuvierinidae', 139036),
    ('Cyerce katiae', 'K. Moreno, Gosliner, N. G. Wilson, Krug & Á. Valdés, 2025', 'Cyerce', 'Caliphyllidae', 1814153),
    ('Cyerce liliuokalaniae', 'K. Moreno, Gosliner, N. G. Wilson, Krug & Á. Valdés, 2025', 'Cyerce', 'Caliphyllidae', 1814160),
    ('Cyerce takanoi', 'K. Moreno, Gosliner, N. G. Wilson, Krug & Á. Valdés, 2025', 'Cyerce', 'Caliphyllidae', 1814150),
    ('Cyerce trowbridgeae', 'K. Moreno, Gosliner, N. G. Wilson, Krug & Á. Valdés, 2025', 'Cyerce', 'Caliphyllidae', 1814154),
    ('Cyerce tutela', 'K. Moreno, Gosliner, N. G. Wilson, Krug & Á. Valdés, 2025', 'Cyerce', 'Caliphyllidae', 1814156),
    ('Cyerce whaapi', 'K. Moreno, Gosliner, N. G. Wilson, Krug & Á. Valdés, 2025', 'Cyerce', 'Caliphyllidae', 1814158),
    ('Diacria trispinosa', '(Blainville, 1821)', 'Hyalaea', 'Cavoliniidae', 139045),
    ('Gymnodoris bernardae', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838839),
    ('Gymnodoris boiteuxi', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838840),
    ('Gymnodoris bricei', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838831),
    ('Gymnodoris deniseae', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838830),
    ('Gymnodoris fassioae', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838834),
    ('Gymnodoris feyae', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838836),
    ('Gymnodoris fleuroti', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838827),
    ('Gymnodoris wanaporum', 'De Souza-Canal & Valdés, 2025', 'Gymnodoris', 'Polyceridae', 1838832),
    ('Hantazuia kimotoi', 'Korshunova, K. Fletcher & Martynov, 2025', 'Hantazuia', 'Hantazuidae', 1831199),
    ('Launsina tanyae', 'Ekimova, Carmona, Mikhlina, Grishina, Stanovova, Schepetov, Hoover, De Souza-Canal, K. O. Kuznetsov & Á. Valdés, 2026', 'Launsina', 'Flabellinidae', 1892890),
    ('Novaeolidiella janae', 'Carmona, Martín-Hervás, Pola, Gosliner & Cervera, 2026', 'Novaeolidiella', 'Aeolidiidae', 1875835),
    ('Polycera enesithsaba', 'Toms, Pola, von der Heyden & Gosliner, 2026', 'Polycera', 'Polyceridae', 1874085),
    ('Pseudunela cornuta', '(Challis, 1970)', 'Hedylopsis', 'Pseudunelidae', 555992),
    ('Strubellia paradoxa', '(Strubell, 1892)', 'Acochlidium', 'Strubelliidae', 555985),
    ('Tenellia pinnifera', '(Baba, 1949)', 'Cratena', 'Trinchesiidae', 1898001),
    ('Thecacera melkyi', 'Pola, Paz-Sedano, Martín, L. Warren, Noble & Martín-Hervás, 2026', 'Thecacera', 'Polyceridae', 1883888),
    ('Thecacera sesama', 'H.-Y. Chan & C.-L. Lee, 2026', 'Thecacera', 'Polyceridae', 1888975),
    ('Trapania bourdili', 'Lam & A. Valdés, 2026', 'Trapania', 'Goniodorididae', 1897188),
    ('Trapania joannotae', 'Lam & A. Valdés, 2026', 'Trapania', 'Goniodorididae', 1897189),
    ('Trapania mechineaui', 'Lam & A. Valdés, 2026', 'Trapania', 'Goniodorididae', 1897190),
    ('Trapania rocherensis', 'Lam & A. Valdés, 2026', 'Trapania', 'Goniodorididae', 1897187),
    ('Trapania rollandi', 'Lam & A. Valdés, 2026', 'Trapania', 'Goniodorididae', 1897186),
]
# family -> (order row: order name, sub_order; superfamily)
FAMILIES = {
    'Cavoliniidae': (('Pteropoda', ''), 'Cavolinioidea'),
    'Cliidae': (('Pteropoda', ''), 'Cavolinioidea'),
    'Creseidae': (('Pteropoda', ''), 'Cavolinioidea'),
    'Cuvierinidae': (('Pteropoda', ''), 'Cavolinioidea'),
    'Cymbuliidae': (('Pteropoda', ''), 'Cymbulioidea'),
    'Pseudunelidae': (('Acochlidiacea', ''), 'Acochlidioidea'),
    'Strubelliidae': (('Acochlidiacea', ''), 'Acochlidioidea'),
    'Hantazuidae': (('Nudibranchia', 'Cladobranchia'), 'Aeolidioidea'),
}
SUPERFAMILY_ROWS = [('Pteropoda', 'Cavolinioidea'), ('Pteropoda', 'Cymbulioidea'), ('Acochlidiacea', 'Acochlidioidea')]
GENUS_FAMILY = {'Launsina': 'Flabellinidae'}
DECISION = ('בוצע (09/12/2026, מיגרציה 0153): נוספו לקטלוג {n} מינים מהמהדורה השלישית שמקובלים ב-WoRMS וחסרו בו – שורות '
            'קטלוג בלבד, בלי כרטיס או דף: {names}. שמות שבספר הם שם נרדף ב-WoRMS הומרו לשם המקובל (כולם כבר בקטלוג, '
            'מלבד Creseis clava = Creseis acicula). לא נוספו: Hypselodoris versicolor ו-Trinchesia acinosa (taxon '
            'inquirendum ב-WoRMS), ושמות OCR שלא נמצאו ב-WoRMS (Tayuva fragilis, Tayuva nubilosa, Tambja tabescens, '
            'Marioniopsis distincta, Marioniopsis pustulosa, Phanerophthalmus purpureus).')


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    TaxonOrder = apps.get_model('observations', 'TaxonOrder')
    TaxonFamily = apps.get_model('observations', 'TaxonFamily')
    TaxonGenus = apps.get_model('observations', 'TaxonGenus')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    for order_name, superfamily in SUPERFAMILY_ROWS:
        order = TaxonOrder.objects.filter(name=order_name, rank='order').first()
        if order is not None and not TaxonOrder.objects.filter(name=order_name, superfamily=superfamily).exists():
            TaxonOrder.objects.create(name=order_name, sub_order='', superfamily=superfamily, rank='superfamily',
                                      taxonomic_order=order.taxonomic_order)
    for family, ((order_name, sub_order), superfamily) in FAMILIES.items():
        if TaxonFamily.objects.filter(name=family).exists():
            continue
        order = TaxonOrder.objects.filter(name=order_name, sub_order=sub_order, superfamily='').first()
        if order is not None:
            TaxonFamily.objects.create(name=family, order=order, superfamily=superfamily)
    added = []
    for name, author, original, family, aphia in SPECIES:
        genus, epithet = name.split(' ', 1)
        fam = TaxonFamily.objects.filter(name=family).select_related('order').first()
        if not TaxonGenus.objects.filter(name=genus).exists() and fam is not None:
            TaxonGenus.objects.create(name=genus, family=fam, sources=WORMS.format(aphia))
        if Species.objects.filter(scientific_name=name).exists() or fam is None:
            continue
        Species.objects.create(scientific_name=name, genus=genus, species=epithet, author=author,
                               original_genus=original, accepted_genus=genus, accepted_species=epithet,
                               order=fam.order.name, superfamily=fam.superfamily, family=family,
                               sources=WORMS.format(aphia) + '\n' + BOOK)
        added.append(name)
    for genus, family in GENUS_FAMILY.items():
        fam = TaxonFamily.objects.filter(name=family).first()
        if fam is not None and not TaxonGenus.objects.filter(name=genus).exists():
            TaxonGenus.objects.create(name=genus, family=fam)
    task = Issue.objects.filter(transfer_id=TASK_87, status__in=('open', 'checking', 'decided')).first()
    if task is not None:
        text = DECISION.format(n=len(SPECIES), names=', '.join(n for n, *_ in SPECIES))
        if 'מיגרציה 0153' not in task.decision: task.decision = (task.decision.strip() + '\n' + text).strip()
        task.status = 'fixed'; task.fixed_on = task.fixed_on or date.today(); task.action_catalog = 'done'
        task.save()


class Migration(migrations.Migration):
    dependencies = [('observations', '0152_coryphellina_flamma_task_88_closed')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
