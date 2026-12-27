import csv
from datetime import datetime, time

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Avg, Count, Max, Min
from django.db.models.functions import TruncHour
from django.http import HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework import generics
from rest_framework.response import Response

from paho.mqtt import publish

from .prevision import prevoir
from .services import traiter_mesure
from .models import Dht11, Incident
from .serializers import DHT11serialize, IncidentSerializer


MAX_POINTS = 600


class PasAdministrateur(BasePermission):
    """Compte connecté qui n'est pas l'administrateur : lui n'a pas accès aux mesures."""
    message = "Réservé aux opérateurs."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and not request.user.is_superuser)


def lire_instant(texte, fin_de_journee=False):
    """Date ou date-heure -> datetime avec fuseau. None si vide, ValueError si invalide."""
    if not texte:
        return None
    jour = None
    try:
        jour = parse_date(texte)  # testé en premier : parse_datetime accepte aussi une date seule (minuit)
    except ValueError:
        raise ValueError(texte)
    if jour is not None:
        # Une date seule désigne la journée entière : début à 00:00, fin à 23:59:59
        instant = datetime.combine(jour, time.max if fin_de_journee else time.min)
    else:
        instant = parse_datetime(texte)
        if instant is None:
            raise ValueError(texte)
    if timezone.is_naive(instant):
        instant = timezone.make_aware(instant)
    return instant


@api_view(['GET'])
@permission_classes([PasAdministrateur])
def Dlist(request):
    all_data = Dht11.objects.all()
    data = DHT11serialize(all_data, many=True).data
    return Response({'data': data})


@api_view(['GET'])
@permission_classes([PasAdministrateur])
def Dlatest(request):
    try:
        limit = min(int(request.GET.get('limit', 50)), 500)
    except ValueError:
        limit = 50

    rows = Dht11.objects.exclude(temp__isnull=True)

    # Filtre de période : ?du=...&au=... (date ou date et heure ; sans fuseau = heure locale)
    debut, fin = request.GET.get('du'), request.GET.get('au')
    if debut or fin:
        try:
            debut, fin = lire_instant(debut), lire_instant(fin, fin_de_journee=True)
        except ValueError:
            return Response({'error': 'période invalide, format AAAA-MM-JJ ou AAAA-MM-JJTHH:MM'}, status=400)
        if debut and fin and debut > fin:
            return Response({'error': "le début doit précéder la fin"}, status=400)
        if debut:
            rows = rows.filter(dt__gte=debut)
        if fin:
            rows = rows.filter(dt__lte=fin)
        # Sur une longue période on garde au plus MAX_POINTS points, répartis sur toute la période
        liste = list(rows.order_by('dt'))
        pas = max(1, -(-len(liste) // MAX_POINTS))
        if pas > 1:
            liste = liste[::pas] + ([liste[-1]] if (len(liste) - 1) % pas else [])
        return Response({'data': DHT11serialize(liste, many=True).data, 'total': len(liste)})

    rows = rows.order_by('-dt')[:limit]
    data = DHT11serialize(list(reversed(rows)), many=True).data
    return Response({'data': data})


@api_view(['POST'])
@permission_classes([PasAdministrateur])
def led(request):
    state = str(request.data.get('state', '')).upper()
    if state not in ('ON', 'OFF'):
        return Response({'error': 'state must be ON or OFF'}, status=400)

    try:
        publish.single(settings.MQTT_TOPIC_LED, state, qos=1,
                       hostname=settings.MQTT_HOST, port=settings.MQTT_PORT)
    except OSError as e:
        return Response({'error': f'MQTT broker unreachable: {e}'}, status=503)

    return Response({'state': state})


class Dhtviews(generics.CreateAPIView):
    queryset = Dht11.objects.all()
    serializer_class = DHT11serialize

    # /api/post reste public : c'est la route du capteur (à sécuriser avant tout déploiement)
    @transaction.atomic
    def perform_create(self, serializer):
        mesure = serializer.save()
        traiter_mesure(mesure)  # incidents + alertes, ne fait jamais échouer l'API


@api_view(['GET'])
@permission_classes([PasAdministrateur])
def status(request):
    last = Dht11.objects.exclude(temp__isnull=True).order_by('-dt').first()
    incident = Incident.objects.filter(en_cours=True).first()
    age = (timezone.now() - last.dt).total_seconds() if last else None
    return Response({
        'last': DHT11serialize(last).data if last else None,
        'age_seconds': age,
        'stale': age is None or age > settings.DATA_MAX_AGE_MINUTES * 60,
        'incident': IncidentSerializer(incident).data if incident else None,
        'prevision': prevoir(),
    })


def day_measures(request):
    """Mesures du jour demandé (?date=AAAA-MM-JJ, aujourd'hui par défaut). ValueError si date invalide."""
    raw = request.GET.get('date')
    day = parse_date(raw) if raw else timezone.localdate()  # parse_date lève ValueError si la date n'existe pas
    if day is None:
        raise ValueError(raw)
    return day, Dht11.objects.filter(dt__date=day, temp__isnull=False).order_by('dt')


@api_view(['GET'])
@permission_classes([PasAdministrateur])
def history(request):
    try:
        day, rows = day_measures(request)
    except ValueError:
        return Response({'error': 'date invalide, format AAAA-MM-JJ'}, status=400)

    stats = rows.aggregate(
        count=Count('id'), temp_min=Min('temp'), temp_max=Max('temp'), temp_avg=Avg('temp'),
        hum_min=Min('hum'), hum_max=Max('hum'), hum_avg=Avg('hum'))
    hours = (rows.annotate(hour=TruncHour('dt')).order_by().values('hour')
             .annotate(count=Count('id'), temp_min=Min('temp'), temp_max=Max('temp'),
                       temp_avg=Avg('temp'), hum_avg=Avg('hum'))
             .order_by('hour'))
    return Response({'date': day, 'stats': stats, 'hours': list(hours)})


@login_required
def export_csv(request):
    if request.user.is_superuser:
        return HttpResponseForbidden("Réservé aux opérateurs")
    try:
        day, rows = day_measures(request)
    except ValueError:
        return HttpResponse('date invalide, format AAAA-MM-JJ', status=400)

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="mesures_{day}.csv"'
    writer = csv.writer(response)
    writer.writerow(['id', 'date_heure', 'temperature_c', 'humidite_pct'])
    for r in rows.iterator():
        writer.writerow([r.id, timezone.localtime(r.dt).strftime('%Y-%m-%d %H:%M:%S'), r.temp, r.hum])
    return response
