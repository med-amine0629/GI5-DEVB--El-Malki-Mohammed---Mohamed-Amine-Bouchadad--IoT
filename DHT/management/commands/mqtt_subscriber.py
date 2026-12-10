import json
import math

import paho.mqtt.client as mqtt
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from DHT.incidents import process_measure
from DHT.models import Dht11


def parse_measure(payload):
    """Return (temp, hum), or raise ValueError if the message is invalid."""
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("JSON object expected")

    values = []
    for long_name, short_name in (("temperature", "temp"), ("humidity", "hum")):
        value = data.get(long_name, data.get(short_name))
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"missing or invalid '{long_name}'")
        values.append(float(value))
    return tuple(values)


class Command(BaseCommand):
    help = "Receive DHT11 measures over MQTT and save them in the database"

    def handle(self, *args, **options):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.on_connect = self.on_connect
        client.on_message = self.on_message

        try:
            client.connect(settings.MQTT_HOST, settings.MQTT_PORT)
        except OSError as e:
            raise CommandError(f"Broker MQTT inaccessible: {e}")

        try:
            client.loop_forever()  # reconnects automatically
        except KeyboardInterrupt:
            client.disconnect()

    def log(self, text):
        self.stdout.write(text)
        self.stdout.flush()

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.log(f"Connexion MQTT refusée: {reason_code}")
            return
        client.subscribe(settings.MQTT_TOPIC_SENSORS)
        self.log("MQTT connecté")

    def on_message(self, client, userdata, message):
        # An error here must not stop the subscriber
        try:
            temp, hum = parse_measure(message.payload)
            close_old_connections()
            measure = Dht11.objects.create(temp=temp, hum=hum)
            process_measure(measure)
        except Exception as e:
            self.log(f"Message ignoré ({message.topic}): {e}")
            return
        self.log(f"{message.topic}: temp={temp} hum={hum}")
