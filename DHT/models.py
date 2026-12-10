from django.db import models

# Create your models here.
class Dht11(models.Model):
    temp = models.FloatField(null=True)
    hum = models.FloatField(null=True)
    dt = models.DateTimeField(auto_now_add=True,null=True)

class Operator(models.Model):
    LEVELS = [(1, 'Niveau 1'), (2, 'Niveau 2'), (3, 'Niveau 3')]

    name = models.CharField(max_length=100)
    level = models.PositiveSmallIntegerField(choices=LEVELS, unique=True)
    telegram_username = models.CharField(
        max_length=64, blank=True,
        help_text="Sans @, pour mentionner l'opérateur dans le groupe Telegram")

    class Meta:
        ordering = ['level']

    def __str__(self):
        return f"{self.name} (niveau {self.level})"


class Incident(models.Model):
    start = models.DateTimeField()
    end = models.DateTimeField(null=True, blank=True)
    alert_count = models.PositiveIntegerField(default=0)
    max_temp = models.FloatField()
    min_temp = models.FloatField()
    level = models.PositiveSmallIntegerField(default=0)  # dernier niveau d'opérateur invité

    class Meta:
        ordering = ['-start']

    def __str__(self):
        return f"Incident #{self.pk}"

    @property
    def is_open(self):
        return self.end is None

    @property
    def duration(self):
        from django.utils import timezone
        return (self.end or timezone.now()) - self.start

    @property
    def duration_display(self):
        total = int(self.duration.total_seconds())
        hours, rest = divmod(total, 3600)
        minutes, seconds = divmod(rest, 60)
        if hours:
            return f"{hours} h {minutes:02d} min"
        return f"{minutes} min {seconds:02d} s"


class Comment(models.Model):
    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(Operator, on_delete=models.SET_NULL, null=True, blank=True)  # vide = message système
    text = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created', 'id']
