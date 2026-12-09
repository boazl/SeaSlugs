"""Owner's decision (09/12/2026): the cards renamed in place (same row, observations and address) whose address still
carries a different name -- another genus or epithet -- take an address after their current name, and the old address
redirects there for good (301, historical_species_redirects.json): links, shares and search results keep working.
Cards whose address differs only by "cf." or a missing variant letter keep it. Only where the card still has the old
address and the new one is free. Safe in both environments, done once."""
from django.db import migrations

RENAMES = [
    ('aegires-sp-7-phillipines-indo-pacific-south-china-sea',
     'aegires-sp-12-phillipines-indo-pacific-south-china-sea'),
    ('eubranchus-sp-26-phillipines-indo-pacific-south-china-sea',
     'longibranchus-putnami-phillipines-indo-pacific-south-china-sea'),
    ('haminoea-sp-5-phillipines-indo-pacific-south-china-sea',
     'liloa-sp-9-phillipines-indo-pacific-south-china-sea'),
    ('marionia-sp-24-phillipines-indo-pacific-south-china-sea',
     'marioniopsis-sp-22-phillipines-indo-pacific-south-china-sea'),
    ('marionia-sp-6-phillipines-indo-pacific-south-china-sea',
     'marioniopsis-sp-11-phillipines-indo-pacific-south-china-sea'),
    ('tritonia-sp-4-phillipines-indo-pacific-south-china-sea',
     'marioniopsis-sp-6-phillipines-indo-pacific-south-china-sea'),
    ('tritonia-sp-3-phillipines-indo-pacific-south-china-sea',
     'marioniopsis-sp-23-phillipines-indo-pacific-south-china-sea'),
    ('dermatobranchus-sp-6-phillipines-indo-pacific-south-china-sea',
     'armina-sp-10-phillipines-indo-pacific-south-china-sea'),
    ('goniodoridella-sp-8-phillipines-indo-pacific-south-china-sea',
     'murphydoris-cobbi-phillipines-indo-pacific-south-china-sea'),
    ('thecacera-sp-8-phillipines-indo-pacific-south-china-sea',
     'thecacera-pikachu-phillipines-indo-pacific-south-china-sea'),
    ('tenellia-minor-phillipines-indo-pacific-south-china-sea',
     'phestilla-minor-phillipines-indo-pacific-south-china-sea'),
    ('thuridilla-ratna-solomon-islands-pacific-ocen-solomon-sea',
     'thuridilla-sp-7-solomon-islands-pacific-ocen-solomon-sea'),
    ('phyllidia-rueppelii-papua-new-guinea-png-pacific-ocen-bismarck-sea',
     'phyllidia-picta-papua-new-guinea-png-pacific-ocen-bismarck-sea'),
]


def forwards(apps, schema_editor):
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    for old, new in RENAMES:
        if SpeciesArea.objects.filter(slug=new).exists():
            continue
        SpeciesArea.objects.filter(slug=old).update(slug=new)


class Migration(migrations.Migration):
    dependencies = [('observations', '0146_worms_names_merged')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
