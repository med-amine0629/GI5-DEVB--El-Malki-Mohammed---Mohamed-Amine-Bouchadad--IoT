from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


# Create your models here.
class Dht11(models.Model):
    temp = models.FloatField(null=True, validators=[MinValueValidator(-40), MaxValueValidator(85)])
    hum = models.FloatField(null=True, validators=[MinValueValidator(0), MaxValueValidator(100)])
    dt = models.DateTimeField(auto_now_add=True,null=True)


class Operateur(models.Model):
    class Role(models.TextChoices):
        TECH = "TECH", "Technical Fridge Manager"
        MANAGER = "MANAGER", "Fridge Manager"
        CEO = "CEO", "CEO"

    # Numéro du rôle : il sert d'index pour ackN / messageN et de niveau d'escalade
    NIVEAUX = {"TECH": 1, "MANAGER": 2, "CEO": 3}

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=10, choices=Role.choices, unique=True)
    telephone = models.CharField(max_length=25)
    token_telegram = models.CharField(max_length=200, blank=True)
    chat_id_telegram = models.CharField(max_length=50, blank=True)

    def __str__(self):
        return self.user.username

    @property
    def niveau(self):
        return self.NIVEAUX[self.role]

    @classmethod
    def role_du_niveau(cls, niveau):
        return next(role for role, n in cls.NIVEAUX.items() if n == niveau)

    @classmethod
    def roles_jusqua(cls, niveau):
        """Rôles invités quand l'incident est au niveau d'escalade `niveau`."""
        return [role for role, n in cls.NIVEAUX.items() if n <= niveau]


class Incident(models.Model):
    debut = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    en_cours = models.BooleanField(default=True)
    temperature_min = models.FloatField()
    temperature_max = models.FloatField()
    ack1 = models.BooleanField(default=False)
    ack2 = models.BooleanField(default=False)
    ack3 = models.BooleanField(default=False)
    message1 = models.TextField(blank=True)
    message2 = models.TextField(blank=True)
    message3 = models.TextField(blank=True)
    # Qui a acquitté et quand (journal d'audit)
    ack1_at = models.DateTimeField(null=True, blank=True)
    ack2_at = models.DateTimeField(null=True, blank=True)
    ack3_at = models.DateTimeField(null=True, blank=True)
    ack1_par = models.CharField(max_length=200, blank=True)
    ack2_par = models.CharField(max_length=200, blank=True)
    ack3_par = models.CharField(max_length=200, blank=True)
    # Passé à True quand l'incident dépasse INCIDENT_MAX_HOURS (une seule alerte)
    limite_depassee = models.BooleanField(default=False)
    duree = models.DurationField(null=True, blank=True)
    # Compteur d'alertes et niveau d'opérateur invité (escalade)
    alert_count = models.PositiveIntegerField(default=0)
    level = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-debut']

    def __str__(self):
        return f"Incident #{self.pk}"

    def cloturer(self, instant):
        if self.en_cours:
            self.fin = instant
            self.duree = instant - self.debut
            self.en_cours = False
            self.save()

    @property
    def is_open(self):
        return self.en_cours

    @property
    def depasse_limite(self):
        """Hors plage depuis plus de INCIDENT_MAX_HOURS (en cours, ou fini après ce délai)."""
        return self.limite_depassee or self.duration >= timedelta(hours=settings.INCIDENT_MAX_HOURS)

    @property
    def duration(self):
        if not self.en_cours and self.duree is not None:
            return self.duree
        return timezone.now() - self.debut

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
    author = models.ForeignKey(Operateur, on_delete=models.SET_NULL, null=True, blank=True)  # vide = message système
    auteur_admin = models.CharField(max_length=150, blank=True)  # nom du superutilisateur qui a écrit
    text = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created', 'id']


class TentativeConnexion(models.Model):
    """Journal des connexions, réussies ou non : sert à repérer les attaques."""
    username = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    succes = models.BooleanField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created', '-id']
