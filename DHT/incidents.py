"""Gestion des incidents de la chaîne du froid.

Chaque nouvelle mesure (HTTP ou MQTT) passe par process_measure :
- température hors plage : ouvre l'incident ou incrémente son compteur ;
- le compteur invite les opérateurs selon ESCALATION_THRESHOLDS ;
- température revenue dans la plage : clôture l'incident.
"""
import logging

import requests
from django.conf import settings
from django.db import transaction

from .models import Comment, Incident, Operator

log = logging.getLogger(__name__)


def in_range(temp):
    return settings.COLD_CHAIN_MIN_TEMP <= temp <= settings.COLD_CHAIN_MAX_TEMP


def level_for(alert_count):
    level = 0
    for threshold, lvl in sorted(settings.ESCALATION_THRESHOLDS.items()):
        if alert_count >= threshold:
            level = max(level, lvl)
    return level


def incident_url(incident):
    if not settings.SITE_URL:
        return ''
    return f"{settings.SITE_URL}/incidents/{incident.pk}/"


def invite_operator(incident, level, temp):
    """Ajoute l'invitation dans le chat de l'incident et renvoie le message Telegram."""
    operator = Operator.objects.filter(level=level).first()
    who = str(operator) if operator else f"aucun opérateur de niveau {level} configuré"
    Comment.objects.create(
        incident=incident,
        text=f"Alerte n°{incident.alert_count} ({temp} °C) : {who} invité à commenter.")

    mention = f" @{operator.telegram_username}" if operator and operator.telegram_username else ""
    return (f"🚨 Incident #{incident.pk} : {temp} °C hors plage "
            f"[{settings.COLD_CHAIN_MIN_TEMP}-{settings.COLD_CHAIN_MAX_TEMP} °C], "
            f"compteur = {incident.alert_count}. Opérateur niveau {level} : {who}{mention}. "
            f"{incident_url(incident)}").strip()


def send_telegram(text):
    """Envoie au groupe Telegram. Ne lève jamais d'exception."""
    token, chat_id = settings.TELEGRAM_TOKEN, settings.TELEGRAM_CHAT_ID
    if not (token and chat_id):
        return False
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={'chat_id': chat_id, 'text': text}, timeout=5)
        response.raise_for_status()
        return True
    except requests.RequestException as e:
        # Pas le message complet : il contient l'URL avec le token
        log.warning("Envoi Telegram échoué (%s)", type(e).__name__)
        return False


def process_measure(measure):
    """Met à jour les incidents pour une nouvelle mesure. Ne fait jamais échouer l'appelant."""
    if measure.temp is None:
        return None
    try:
        notifications = []
        with transaction.atomic():
            incident = Incident.objects.select_for_update().filter(end__isnull=True).first()

            if in_range(measure.temp):
                if incident:
                    incident.end = measure.dt
                    incident.save(update_fields=['end'])
                    text = f"Incident clôturé : température revenue à {measure.temp} °C."
                    Comment.objects.create(incident=incident, text=text)
                    notifications.append(f"✅ Incident #{incident.pk} : {text} {incident_url(incident)}".strip())
            else:
                if incident is None:
                    incident = Incident(start=measure.dt, max_temp=measure.temp, min_temp=measure.temp)
                incident.alert_count += 1
                incident.max_temp = max(incident.max_temp, measure.temp)
                incident.min_temp = min(incident.min_temp, measure.temp)
                old_level = incident.level
                incident.level = max(old_level, level_for(incident.alert_count))
                incident.save()
                for level in range(old_level + 1, incident.level + 1):
                    notifications.append(invite_operator(incident, level, measure.temp))

        for text in notifications:
            send_telegram(text)
        return incident
    except Exception:
        log.exception("Traitement de l'incident échoué pour la mesure %s", measure.pk)
        return None
