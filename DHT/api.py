import csv

from django.conf import settings
from django.db.models import Avg, Count, Max, Min
from django.db.models.functions import TruncHour
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date

from rest_framework.decorators import api_view
from rest_framework import generics
from rest_framework.response import Response

from paho.mqtt import publish

from .incidents import process_measure
from .models import Dht11, Incident
from .serializers import DHT11serialize, IncidentSerializer


@api_view(['GET'])
def Dlist(request):
    all_data = Dht11.objects.all()
    data = DHT11serialize(all_data, many=True).data
    return Response({'data': data})


@api_view(['GET'])
def Dlatest(request):
    try:
        limit = min(int(request.GET.get('limit', 50)), 500)
    except ValueError:
        limit = 50

    rows = Dht11.objects.exclude(
        temp__isnull=True
    ).order_by('-dt')[:limit]

    data = DHT11serialize(list(reversed(rows)), many=True).data
    return Response({'data': data})


@api_view(['POST'])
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

    def perform_create(self, serializer):
        measure = serializer.save()
        process_measure(measure)  # incidents + alertes, ne fait jamais échouer l'API


@api_view(['GET'])
def status(request):
    last = Dht11.objects.exclude(temp__isnull=True).order_by('-dt').first()
    incident = Incident.objects.filter(end__isnull=True).first()
    age = (timezone.now() - last.dt).total_seconds() if last else None
    return Response({
        'last': DHT11serialize(last).data if last else None,
        'age_seconds': age,
        'stale': age is None or age > settings.DATA_MAX_AGE_MINUTES * 60,
        'incident': IncidentSerializer(incident).data if incident else None,
    })


def day_measures(request):
    """Mesures du jour demandé (?date=AAAA-MM-JJ, aujourd'hui par défaut). ValueError si date invalide."""
    raw = request.GET.get('date')
    day = parse_date(raw) if raw else timezone.localdate()  # parse_date lève ValueError si la date n'existe pas
    if day is None:
        raise ValueError(raw)
    return day, Dht11.objects.filter(dt__date=day, temp__isnull=False).order_by('dt')


@api_view(['GET'])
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


def export_csv(request):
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
