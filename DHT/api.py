
from .models import Dht11
from .serializers import DHT11serialize

from django.core.mail import send_mail
from django.conf import settings

from rest_framework.decorators import api_view
from rest_framework import generics
from rest_framework.response import Response

from paho.mqtt import publish

import telebot

bot = telebot.TeleBot(
    settings.TELEGRAM_TOKEN,
    threaded=False
)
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
        data = serializer.save()

        temperature = data.temp

        if temperature is not None and temperature > 20:

            message = f"Alerte ! Temperature = {temperature} °C"

            # Gmail notification
            send_mail(
                subject="Alerte Temperature",
                message=message,
                from_email=settings.EMAIL_HOST_USER,
                recipient_list=["aminebouchadad04@gmail.com"],
                fail_silently=False
            )

            # Telegram notification

            bot.send_message(
                settings.TELEGRAM_CHAT_ID,
                message
            )
