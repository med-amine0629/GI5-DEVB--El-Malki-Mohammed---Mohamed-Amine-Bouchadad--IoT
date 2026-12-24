"""Prévision de la température dans 15 minutes (voir ml/entrainer_modele.py).

C'est une indication : les alertes restent basées sur les mesures réelles.
"""
import json
import logging
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from .models import Dht11
from .services import dans_la_plage

log = logging.getLogger(__name__)
FICHIER = Path(__file__).with_name('modele_prevision.json')

AGE_MAX = timedelta(minutes=2)      # la dernière mesure doit être récente
TOLERANCE = timedelta(seconds=90)   # écart accepté autour de t-5, t-10 et t-15 min
DUREE_MIN_TENDANCE = timedelta(minutes=3)


@lru_cache(maxsize=1)
def charger_modele():
    return json.loads(FICHIER.read_text(encoding='utf-8'))


def predire(modele, entrees):
    """Moyenne des arbres de la forêt."""
    total = 0.0
    for arbre in modele['arbres']:
        noeud = arbre[0]
        while len(noeud) > 1:
            entree, seuil, gauche, droite = noeud
            noeud = arbre[gauche if entrees[entree] <= seuil else droite]
        total += noeud[0]
    return total / len(modele['arbres'])


def temperature_autour(instant):
    """Mesure la plus proche de `instant` (à TOLERANCE près), ou None."""
    proches = Dht11.objects.filter(temp__isnull=False, dt__range=(instant - TOLERANCE, instant + TOLERANCE))
    avant = proches.filter(dt__lte=instant).order_by('-dt').first()
    apres = proches.filter(dt__gt=instant).order_by('dt').first()
    candidates = [m for m in (avant, apres) if m]
    return min(candidates, key=lambda m: abs(m.dt - instant)).temp if candidates else None


def indisponible(raison):
    return {'disponible': False, 'methode': '', 'raison': raison, 'valeur': None, 'alerte': False}


def resultat(methode, raison, valeur, actuelle):
    return {'disponible': True, 'methode': methode, 'raison': raison, 'valeur': round(valeur, 2),
            # Alerte préventive : normal maintenant, hors plage prévu
            'alerte': dans_la_plage(actuelle) and not dans_la_plage(valeur)}


def par_modele(derniere):
    """Prévision du modèle, ou None s'il ne peut pas répondre (historique incomplet, température inconnue)."""
    modele = charger_modele()
    # Appris sur une enceinte réglée à une autre plage, le modèle se tromperait : on ne l'utilise pas
    if modele['plage'] != [settings.COLD_CHAIN_MIN_TEMP, settings.COLD_CHAIN_MAX_TEMP]:
        return None
    entrees = [derniere.temp] + [temperature_autour(derniere.dt - timedelta(minutes=k)) for k in (5, 10, 15)]
    if any(t is None for t in entrees):
        return None
    # Une forêt ne sait pas extrapoler : hors des températures apprises, elle donnerait un résultat faux
    if not all(modele['temp_min'] <= t <= modele['temp_max'] for t in entrees):
        return None
    return predire(modele, entrees)


def par_tendance(derniere):
    """Prolonge de 15 min la droite ajustée sur les 15 dernières minutes. None si moins de 3 min de mesures."""
    mesures = list(Dht11.objects.filter(temp__isnull=False, dt__gte=derniere.dt - timedelta(minutes=15),
                                        dt__lte=derniere.dt).values_list('dt', 'temp'))
    if not mesures or derniere.dt - min(dt for dt, _ in mesures) < DUREE_MIN_TENDANCE:
        return None
    x = [(dt - derniere.dt).total_seconds() / 60 for dt, _ in mesures]  # en minutes
    y = [temp for _, temp in mesures]
    mx, my = sum(x) / len(x), sum(y) / len(y)
    pente = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sum((a - mx) ** 2 for a in x)
    bas, haut = settings.SENSOR_TEMP_LIMITS
    return min(max(derniere.temp + pente * 15, bas), haut)


def prevoir(maintenant=None):
    """Prévision à partir des mesures en base. Ne lève jamais d'exception."""
    try:
        maintenant = maintenant or timezone.now()
        derniere = Dht11.objects.exclude(temp__isnull=True).order_by('-dt').first()
        if derniere is None or maintenant - derniere.dt > AGE_MAX:
            return indisponible("Pas de mesure récente.")

        valeur = par_modele(derniere)
        if valeur is not None:
            return resultat('modele', "Estimation du modèle.", valeur, derniere.temp)

        valeur = par_tendance(derniere)
        if valeur is not None:
            return resultat('tendance', "Estimation d'après la tendance récente : "
                                        "le modèle ne couvre pas cette situation.", valeur, derniere.temp)
        return indisponible("Il faut au moins 3 minutes de mesures.")
    except Exception:
        log.exception("Prévision impossible")
        return indisponible("Prévision indisponible.")
