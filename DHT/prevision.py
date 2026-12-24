"""Prévision de la température dans 15 minutes (voir ml/entrainer_modele.py).

C'est une indication : les alertes restent basées sur les mesures réelles.
"""
import json
import logging
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.utils import timezone

from .models import Dht11
from .services import dans_la_plage

log = logging.getLogger(__name__)
FICHIER = Path(__file__).with_name('modele_prevision.json')

AGE_MAX = timedelta(minutes=2)      # la dernière mesure doit être récente
TOLERANCE = timedelta(seconds=90)   # écart accepté autour de t-5, t-10 et t-15 min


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
    return {'disponible': False, 'raison': raison, 'valeur': None, 'alerte': False}


def prevoir(maintenant=None):
    """Prévision à partir des mesures en base. Ne lève jamais d'exception."""
    try:
        maintenant = maintenant or timezone.now()
        modele = charger_modele()
        derniere = Dht11.objects.exclude(temp__isnull=True).order_by('-dt').first()
        if derniere is None or maintenant - derniere.dt > AGE_MAX:
            return indisponible("Pas de mesure récente.")

        entrees = [derniere.temp] + [temperature_autour(derniere.dt - timedelta(minutes=k)) for k in (5, 10, 15)]
        if any(t is None for t in entrees):
            return indisponible("Il faut 15 minutes de mesures continues.")

        # Une forêt ne sait pas extrapoler : hors des températures apprises, elle donnerait un résultat faux
        if not all(modele['temp_min'] <= t <= modele['temp_max'] for t in entrees):
            return indisponible(f"Température hors du domaine appris "
                                f"({modele['temp_min']:g} à {modele['temp_max']:g} °C).")

        valeur = predire(modele, entrees)
        return {'disponible': True, 'raison': '', 'valeur': round(valeur, 2),
                # Alerte préventive : normal maintenant, hors plage prévu
                'alerte': dans_la_plage(derniere.temp) and not dans_la_plage(valeur)}
    except Exception:
        log.exception("Prévision impossible")
        return indisponible("Prévision indisponible.")
