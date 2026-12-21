"""Owner's decision (21/12/2026): two species changes made in the observation edit form before the automatic redirect
(0158) left their old cards empty, and those addresses answered 404. They now lead for good to the new cards
(SpeciesRedirect): Micromelo undatus -> Micromelo barbarae (#227, 21/11/2026) and Tenellia sp. B -> Tenellia sp.
(#133, 04/12/2026). Only where the old card has no published observation and the new card exists. Safe in both
environments, done once."""
from django.db import migrations

REDIRECTS = [
    ('micromelo-undatus-phillipines-indo-pacific-south-china-sea',
     'micromelo-barbarae-philippines-indo-pacific-south-china-sea', '33d8bf52-c4f1-4336-a286-005ef79cec82'),
    ('tenellia-sp-b-phillipines-indo-pacific-south-china-sea',
     'tenellia-sp-philippines-indo-pacific-south-china-sea', 'cefa1d63-a67a-4ed2-979e-81bdc14a8409'),
]


def forwards(apps, schema_editor):
    SpeciesArea = apps.get_model('observations', 'SpeciesArea')
    Sample = apps.get_model('observations', 'Sample')
    SpeciesRedirect = apps.get_model('observations', 'SpeciesRedirect')
    for old, new, sample_id in REDIRECTS:
        area = SpeciesArea.objects.filter(slug=old).first()
        if area is None or not SpeciesArea.objects.filter(slug=new).exists():
            continue
        if Sample.objects.filter(kind='species', species_id=area.species_id, status='published', deleted_at__isnull=True,
                                 trip__country_id=area.country_id, trip__region__sea_id=area.sea_id,
                                 undetermined_variant=area.undetermined_variant).exists():
            continue                                    # the old card still shows observations
        SpeciesRedirect.objects.update_or_create(old_slug=old, defaults={'current_slug': new, 'sample_transfer_id': sample_id})


class Migration(migrations.Migration):
    dependencies = [('observations', '0158_species_redirect_and_change_log')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
