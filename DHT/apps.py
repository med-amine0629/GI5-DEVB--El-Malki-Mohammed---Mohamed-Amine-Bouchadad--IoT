from django.apps import AppConfig


class DhtConfig(AppConfig):
    name = 'DHT'

    def ready(self):
        from . import signals  # noqa: F401  (branche le journal des connexions)
