from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q

from DHT.models import Dht11


class Command(BaseCommand):
    help = ("Supprime les mesures invalides : vides, ou hors des limites physiques du capteur "
            "(par exemple une humidité négative). Sans --appliquer, affiche seulement ce qui serait supprimé.")

    def add_arguments(self, parser):
        parser.add_argument("--appliquer", action="store_true", help="supprime réellement les lignes")

    def handle(self, *args, **options):
        t_min, t_max = settings.SENSOR_TEMP_LIMITS
        h_min, h_max = settings.SENSOR_HUM_LIMITS
        vides = Q(temp__isnull=True, hum__isnull=True)
        hors_limites = (Q(temp__lt=t_min) | Q(temp__gt=t_max) | Q(hum__lt=h_min) | Q(hum__gt=h_max))

        n_vides = Dht11.objects.filter(vides).count()
        n_hors = Dht11.objects.filter(hors_limites).count()
        self.stdout.write(f"Mesures vides : {n_vides}")
        self.stdout.write(f"Mesures hors limites ({t_min:g} à {t_max:g} °C, {h_min:g} à {h_max:g} %) : {n_hors}")

        if not options["appliquer"]:
            self.stdout.write("Rien n'a été supprimé. Relancez avec --appliquer pour supprimer ces lignes.")
            return
        supprimees, _ = Dht11.objects.filter(vides | hors_limites).delete()
        self.stdout.write(self.style.SUCCESS(f"{supprimees} mesure(s) supprimée(s)."))
