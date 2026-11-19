
from .models import Dht11
from .serializers import DHT11serialize

from django.core.mail import send_mail
from django.conf import settings

from rest_framework.decorators import api_view
from rest_framework import generics
from rest_framework.response import Response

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
