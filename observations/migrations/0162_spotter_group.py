"""The "Spotter" group (observations/spotters.py): the users who may be named as a trip's or an observation's spotter."""
from django.db import migrations


def add_group(apps, schema_editor):
    apps.get_model('auth', 'Group').objects.get_or_create(name='Spotter')


class Migration(migrations.Migration):
    dependencies = [
        ('observations', '0161_spotter'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]
    operations = [migrations.RunPython(add_group, migrations.RunPython.noop)]
