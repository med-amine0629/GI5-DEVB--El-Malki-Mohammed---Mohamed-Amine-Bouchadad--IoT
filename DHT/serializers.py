import math

from django.conf import settings
from rest_framework import serializers

from .models import Dht11, Incident


def verifier_mesure(valeur, bornes, nom, unite):
    """Renvoie la valeur si elle est un nombre fini dans les bornes, sinon lève ValueError. None est accepté."""
    if valeur is None:
        return None
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not math.isfinite(valeur):
        raise ValueError(f"{nom} doit être un nombre")
    bas, haut = bornes
    if not bas <= valeur <= haut:
        raise ValueError(f"{nom} doit être entre {bas:g} et {haut:g} {unite} (reçu : {valeur:g})")
    return float(valeur)


def verifier_temperature(valeur):
    return verifier_mesure(valeur, settings.SENSOR_TEMP_LIMITS, "La température", "°C")


def verifier_humidite(valeur):
    return verifier_mesure(valeur, settings.SENSOR_HUM_LIMITS, "L'humidité", "%")


class DHT11serialize(serializers.ModelSerializer):
    class Meta:
        model = Dht11
        fields = '__all__'

    def to_internal_value(self, data):
        # DRF convertit true/false en 1.0/0.0 : on les refuse avant
        erreurs = {nom: ["Un nombre est attendu."] for nom in ('temp', 'hum') if isinstance(data.get(nom), bool)}
        if erreurs:
            raise serializers.ValidationError(erreurs)
        return super().to_internal_value(data)

    def validate_temp(self, value):
        try:
            return verifier_temperature(value)
        except ValueError as e:
            raise serializers.ValidationError(str(e))

    def validate_hum(self, value):
        try:
            return verifier_humidite(value)
        except ValueError as e:
            raise serializers.ValidationError(str(e))

    def validate(self, data):
        if self.instance is None and data.get('temp') is None and data.get('hum') is None:
            raise serializers.ValidationError("Envoyez au moins 'temp' ou 'hum'.")
        return data


class IncidentSerializer(serializers.ModelSerializer):
    is_open = serializers.BooleanField(read_only=True)
    duration_seconds = serializers.SerializerMethodField()
    depasse_limite = serializers.BooleanField(read_only=True)

    class Meta:
        model = Incident
        fields = ['id', 'debut', 'fin', 'en_cours', 'alert_count', 'temperature_max', 'temperature_min',
                  'level', 'is_open', 'duration_seconds', 'depasse_limite']

    def get_duration_seconds(self, obj):
        return int(obj.duration.total_seconds())
