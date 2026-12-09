"""Owner's report (09/12/2026): after a species change in place, an observation's edit form still showed the old
genus (#7: "Atagema" for Jorunna sp. 9) and the old gallery title ("Atagema sp 13"); saving the form would read
"Atagema" + "sp. 9". Each live observation's order / family / genus text now follows its species where the species
has a value, and a gallery title that names another species -- another genus, or another number -- is cleared (the
card shows the species name; titles like "Cratena sp" for "Cratena sp. A" stay). Safe in both environments."""
import re

from django.db import migrations


def _words(text):
    return re.sub(r'[^a-z0-9 ]', ' ', (text or '').lower()).split()


def names_another_species(title, scientific_name):
    title_words, name_words = _words(title), _words(scientific_name)
    if not title_words or not name_words:
        return False
    if title_words[0] != name_words[0]:
        return True
    numbers = lambda words: [w for w in words if w.isdigit()]
    return bool(numbers(title_words)) and numbers(title_words) != numbers(name_words)


def forwards(apps, schema_editor):
    Sample = apps.get_model('observations', 'Sample')
    rows = Sample.objects.filter(deleted_at__isnull=True, species__isnull=False).select_related('species')
    for sample in rows:
        species, changed = sample.species, []
        for field in ('order', 'family', 'genus'):
            value = getattr(species, field) or ''
            if value and getattr(sample, field) != value:
                setattr(sample, field, value); changed.append(field)
        if sample.title and names_another_species(sample.title, species.scientific_name):
            sample.title = ''; changed.append('title')
        if changed:
            Sample.objects.filter(pk=sample.pk).update(**{field: getattr(sample, field) for field in changed})


class Migration(migrations.Migration):
    dependencies = [('observations', '0147_species_addresses_by_current_name')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
