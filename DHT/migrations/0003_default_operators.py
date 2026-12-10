from django.db import migrations


def create_operators(apps, schema_editor):
    Operator = apps.get_model('DHT', 'Operator')
    for level in (1, 2, 3):
        Operator.objects.get_or_create(level=level, defaults={'name': f"Opérateur {level}"})


class Migration(migrations.Migration):

    dependencies = [
        ('DHT', '0002_incident_operator_comment'),
    ]

    operations = [
        migrations.RunPython(create_operators, migrations.RunPython.noop),
    ]
