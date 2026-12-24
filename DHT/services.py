"""Logique métier des incidents de la chaîne du froid.

Chaque nouvelle mesure (HTTP ou MQTT) passe par traiter_mesure :
- température hors plage : ouvre l'incident ou met à jour son compteur et ses extrêmes ;
- le compteur invite les opérateurs selon ESCALATION_THRESHOLDS ;
- température revenue dans la plage : clôture l'incident.
"""
import logging
from datetime import timedelta

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Comment, Incident, Operateur

log = logging.getLogger(__name__)


def dans_la_plage(temp):
    """Plage normale inclusive : bornes comprises."""
    return settings.COLD_CHAIN_MIN_TEMP <= temp <= settings.COLD_CHAIN_MAX_TEMP


def niveau_pour(alert_count):
    niveau = 0
    for seuil, n in sorted(settings.ESCALATION_THRESHOLDS.items()):
        if alert_count >= seuil:
            niveau = max(niveau, n)
    return niveau


def incident_url(incident):
    if not settings.SITE_URL:
        return ''
    return f"{settings.SITE_URL}/incidents/{incident.pk}/"


def inviter_operateur(incident, niveau, temp):
    """Ajoute l'invitation dans le chat de l'incident et renvoie le message Telegram."""
    role = Operateur.role_du_niveau(niveau)
    label = Operateur.Role(role).label
    operateur = Operateur.objects.filter(role=role).first()
    qui = f"{label} ({operateur})" if operateur else f"aucun opérateur {label} configuré"
    Comment.objects.create(
        incident=incident,
        text=f"Alerte n°{incident.alert_count} ({temp} °C) : {qui} invité à commenter.")

    return (f"🚨 Incident #{incident.pk} : {temp} °C hors plage "
            f"[{settings.COLD_CHAIN_MIN_TEMP}-{settings.COLD_CHAIN_MAX_TEMP} °C], "
            f"compteur = {incident.alert_count}. {qui}. {incident_url(incident)}").strip()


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


def traiter_mesure(mesure):
    """Met à jour les incidents pour une nouvelle mesure. Ne fait jamais échouer l'appelant."""
    t = mesure.temp
    if t is None:
        return None
    try:
        notifications = []
        with transaction.atomic():
            incident = Incident.objects.select_for_update().filter(en_cours=True).first()

            if dans_la_plage(t):
                if incident:
                    incident.cloturer(mesure.dt)
                    texte = f"Incident clôturé : température revenue à {t} °C."
                    Comment.objects.create(incident=incident, text=texte)
                    notifications.append(f"✅ Incident #{incident.pk} : {texte} {incident_url(incident)}".strip())
            else:
                if incident is None:
                    incident = Incident(debut=mesure.dt, temperature_min=t, temperature_max=t)
                incident.alert_count += 1
                incident.temperature_min = min(incident.temperature_min, t)
                incident.temperature_max = max(incident.temperature_max, t)
                ancien_niveau = incident.level
                incident.level = max(ancien_niveau, niveau_pour(incident.alert_count))
                incident.save()
                for niveau in range(ancien_niveau + 1, incident.level + 1):
                    notifications.append(inviter_operateur(incident, niveau, t))

                # Objectif : pas plus de INCIDENT_MAX_HOURS hors plage (une seule alerte)
                limite = timedelta(hours=settings.INCIDENT_MAX_HOURS)
                if not incident.limite_depassee and (mesure.dt or timezone.now()) - incident.debut >= limite:
                    incident.limite_depassee = True
                    incident.save(update_fields=['limite_depassee'])
                    texte = (f"Le produit est hors plage depuis plus de {settings.INCIDENT_MAX_HOURS} h : "
                             "il faut intervenir sans attendre.")
                    Comment.objects.create(incident=incident, text=texte)
                    notifications.append(f"⏰ Incident #{incident.pk} : {texte} {incident_url(incident)}".strip())

            # Les envois réseau attendent la fin de la transaction (celle-ci ou une transaction englobante)
            transaction.on_commit(lambda: [send_telegram(n) for n in notifications])
        return incident
    except Exception:
        log.exception("Traitement de l'incident échoué pour la mesure %s", mesure.pk)
        return None
