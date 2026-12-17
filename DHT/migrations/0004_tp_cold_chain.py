import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def reprendre_incidents(apps, schema_editor):
    """Renseigne en_cours et duree pour les incidents déjà enregistrés."""
    Incident = apps.get_model('DHT', 'Incident')
    for incident in Incident.objects.exclude(fin__isnull=True):
        incident.en_cours = False
        incident.duree = incident.fin - incident.debut
        incident.save(update_fields=['en_cours', 'duree'])


def detacher_auteurs(apps, schema_editor):
    """Les anciens Operator disparaissent : leurs commentaires deviennent des messages système."""
    apps.get_model('DHT', 'Comment').objects.update(author=None)


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('DHT', '0003_default_operators'),
    ]

    operations = [
        migrations.RenameField('incident', 'start', 'debut'),
        migrations.RenameField('incident', 'end', 'fin'),
        migrations.RenameField('incident', 'min_temp', 'temperature_min'),
        migrations.RenameField('incident', 'max_temp', 'temperature_max'),
        migrations.AlterModelOptions('incident', options={'ordering': ['-debut']}),
        migrations.AddField('incident', 'en_cours', models.BooleanField(default=True)),
        migrations.AddField('incident', 'duree', models.DurationField(blank=True, null=True)),
        migrations.AddField('incident', 'ack1', models.BooleanField(default=False)),
        migrations.AddField('incident', 'ack2', models.BooleanField(default=False)),
        migrations.AddField('incident', 'ack3', models.BooleanField(default=False)),
        migrations.AddField('incident', 'message1', models.TextField(blank=True)),
        migrations.AddField('incident', 'message2', models.TextField(blank=True)),
        migrations.AddField('incident', 'message3', models.TextField(blank=True)),
        migrations.RunPython(reprendre_incidents, migrations.RunPython.noop),
        migrations.RunPython(detacher_auteurs, migrations.RunPython.noop),
        migrations.CreateModel(
            name='Operateur',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(choices=[('TECH', 'Technical Fridge Manager'), ('MANAGER', 'Fridge Manager'), ('CEO', 'CEO')], max_length=10, unique=True)),
                ('telephone', models.CharField(max_length=25)),
                ('token_telegram', models.CharField(blank=True, max_length=200)),
                ('chat_id_telegram', models.CharField(blank=True, max_length=50)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AlterField(
            model_name='comment',
            name='author',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='DHT.operateur'),
        ),
        migrations.DeleteModel(name='Operator'),
    ]
