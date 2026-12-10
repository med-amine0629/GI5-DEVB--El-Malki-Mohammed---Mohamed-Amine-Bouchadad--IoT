from rest_framework import serializers
from .models import Dht11, Incident

class DHT11serialize(serializers.ModelSerializer):
    class Meta:
        model = Dht11
        fields = '__all__'


class IncidentSerializer(serializers.ModelSerializer):
    is_open = serializers.BooleanField(read_only=True)
    duration_seconds = serializers.SerializerMethodField()

    class Meta:
        model = Incident
        fields = ['id', 'start', 'end', 'alert_count', 'max_temp', 'min_temp', 'level',
                  'is_open', 'duration_seconds']

    def get_duration_seconds(self, obj):
        return int(obj.duration.total_seconds())
