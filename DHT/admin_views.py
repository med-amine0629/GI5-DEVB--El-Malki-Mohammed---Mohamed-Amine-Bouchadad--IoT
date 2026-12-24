"""Pages d'administration du site, réservées aux superutilisateurs."""
from functools import wraps

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from datetime import timedelta

from django.db import connection
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.timesince import timesince
from django.views.decorators.http import require_POST

from .models import Comment, Dht11, Incident, Operateur, TentativeConnexion

User = get_user_model()


def superuser_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            return HttpResponseForbidden("Réservé aux administrateurs")
        return view(request, *args, **kwargs)
    return wrapper


class UtilisateurForm(forms.Form):
    username = forms.CharField(label="Nom d'utilisateur", max_length=150)
    first_name = forms.CharField(label="Prénom", max_length=150, required=False)
    password = forms.CharField(label="Mot de passe", min_length=6, required=False,
                               widget=forms.PasswordInput(render_value=False))
    role = forms.ChoiceField(label="Rôle", required=False,
                             choices=[("", "Aucun rôle (consultation seulement)")] + Operateur.Role.choices)
    telephone = forms.CharField(label="Téléphone", max_length=25, required=False)
    chat_id_telegram = forms.CharField(label="Identifiant Telegram", max_length=50, required=False)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if user is None:
            self.fields["password"].required = True
        else:
            self.fields["password"].help_text = "Laissez vide pour garder le mot de passe actuel."

    def clean_username(self):
        nom = self.cleaned_data["username"].strip()
        autres = User.objects.filter(username__iexact=nom)
        if self.user is not None:
            autres = autres.exclude(pk=self.user.pk)
        if autres.exists():
            raise forms.ValidationError("Ce nom d'utilisateur existe déjà.")
        return nom

    def clean_role(self):
        role = self.cleaned_data["role"]
        if role:
            autres = Operateur.objects.filter(role=role)
            if self.user is not None:
                autres = autres.exclude(user=self.user)
            if autres.exists():
                raise forms.ValidationError(
                    f"Le rôle {Operateur.Role(role).label} est déjà attribué à {autres.first()}.")
        return role


def enregistrer_utilisateur(form, user=None):
    d = form.cleaned_data
    if user is None:
        user = User(username=d["username"])
    user.username = d["username"]
    user.first_name = d["first_name"]
    if d["password"]:
        user.set_password(d["password"])
    user.save()

    profil = Operateur.objects.filter(user=user).first()
    if d["role"]:
        if profil is None:
            profil = Operateur(user=user)
        profil.role = d["role"]
        profil.telephone = d["telephone"]
        profil.chat_id_telegram = d["chat_id_telegram"]
        profil.save()
    elif profil is not None:
        profil.delete()
    return user


@superuser_required
def utilisateurs(request):
    liste = User.objects.select_related("operateur").order_by("username")
    return render(request, "DHT/gestion_utilisateurs.html", {"utilisateurs": liste})


@superuser_required
def utilisateur_form(request, pk=None):
    user = get_object_or_404(User, pk=pk) if pk else None
    if request.method == "POST":
        form = UtilisateurForm(request.POST, user=user)
        if form.is_valid():
            saved = enregistrer_utilisateur(form, user)
            messages.success(request, f"Utilisateur {saved.username} enregistré.")
            return redirect("gestion_utilisateurs")
    else:
        initial = {}
        if user:
            profil = Operateur.objects.filter(user=user).first()
            initial = {"username": user.username, "first_name": user.first_name,
                       "role": profil.role if profil else "",
                       "telephone": profil.telephone if profil else "",
                       "chat_id_telegram": profil.chat_id_telegram if profil else ""}
        form = UtilisateurForm(initial=initial, user=user)
    return render(request, "DHT/gestion_utilisateur.html", {"form": form, "cible": user})


@superuser_required
@require_POST
def utilisateur_supprimer(request, pk):
    user = get_object_or_404(User, pk=pk)
    if user == request.user:
        messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
    elif user.is_superuser and User.objects.filter(is_superuser=True).count() <= 1:
        messages.error(request, "Impossible de supprimer le dernier administrateur.")
    else:
        user.delete()
        messages.success(request, f"Utilisateur {user.username} supprimé.")
    return redirect("gestion_utilisateurs")


def mesures_invalides():
    t_min, t_max = settings.SENSOR_TEMP_LIMITS
    h_min, h_max = settings.SENSOR_HUM_LIMITS
    return Dht11.objects.filter(
        Q(temp__isnull=True, hum__isnull=True) | Q(temp__lt=t_min) | Q(temp__gt=t_max)
        | Q(hum__lt=h_min) | Q(hum__gt=h_max))


@superuser_required
def mesures(request):
    return render(request, "DHT/gestion_mesures.html", {
        "mesures": Dht11.objects.order_by("-dt", "-id")[:100],
        "total": Dht11.objects.count(),
        "invalides": mesures_invalides().count(),
    })


@superuser_required
@require_POST
def mesure_supprimer(request, pk):
    get_object_or_404(Dht11, pk=pk).delete()
    messages.success(request, "Mesure supprimée.")
    return redirect("gestion_mesures")


@superuser_required
@require_POST
def mesures_nettoyer(request):
    n, _ = mesures_invalides().delete()
    messages.success(request, f"{n} mesure(s) invalide(s) supprimée(s).")
    return redirect("gestion_mesures")


@superuser_required
@require_POST
def incident_cloturer(request, pk):
    incident = get_object_or_404(Incident, pk=pk)
    if incident.en_cours:
        incident.cloturer(timezone.now())
        Comment.objects.create(incident=incident, text=f"Incident clôturé manuellement par l'administrateur {request.user.username}.")
        messages.success(request, "Incident clôturé.")
    return redirect("incident", pk=pk)


@superuser_required
@require_POST
def incident_annuler_ack(request, pk):
    incident = get_object_or_404(Incident, pk=pk)
    try:
        n = int(request.POST.get("niveau", ""))
    except ValueError:
        return HttpResponseForbidden("Niveau invalide")
    if n not in Operateur.NIVEAUX.values():
        return HttpResponseForbidden("Niveau invalide")
    setattr(incident, f"ack{n}", False)
    setattr(incident, f"message{n}", "")
    setattr(incident, f"ack{n}_at", None)
    setattr(incident, f"ack{n}_par", "")
    incident.save(update_fields=[f"ack{n}", f"message{n}", f"ack{n}_at", f"ack{n}_par"])
    role = Operateur.Role(Operateur.role_du_niveau(n)).label
    Comment.objects.create(incident=incident, text=f"{role} : acquittement annulé par l'administrateur {request.user.username}.")
    messages.success(request, "Acquittement annulé.")
    return redirect("incident", pk=pk)


@superuser_required
@require_POST
def incident_supprimer(request, pk):
    get_object_or_404(Incident, pk=pk).delete()
    messages.success(request, "Incident supprimé.")
    return redirect("incidents")


@superuser_required
@require_POST
def commentaire_supprimer(request, pk, comment_pk):
    get_object_or_404(Comment, pk=comment_pk, incident_id=pk).delete()
    return redirect("incident", pk=pk)


SEUIL_ATTAQUE = 5  # échecs depuis une même adresse en une heure


@superuser_required
def securite(request):
    """État du système et journal des connexions, pour l'administrateur."""
    maintenant = timezone.now()
    derniere = Dht11.objects.exclude(temp__isnull=True).order_by('-dt').first()
    age = (maintenant - derniere.dt).total_seconds() if derniere else None
    base_ok = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        base_ok = False

    il_y_a_1h = maintenant - timedelta(hours=1)
    il_y_a_24h = maintenant - timedelta(hours=24)
    suspects = (TentativeConnexion.objects.filter(succes=False, created__gte=il_y_a_1h)
                .exclude(ip__isnull=True).values('ip').annotate(n=Count('id'))
                .filter(n__gte=SEUIL_ATTAQUE).order_by('-n'))
    echecs_24h = TentativeConnexion.objects.filter(succes=False, created__gte=il_y_a_24h).count()

    controles = [
        # (libellé, bon ?, détail)
        ("Application", True, "En marche : cette page vient de répondre."),
        ("Base de données", base_ok, "Accessible." if base_ok else "Inaccessible."),
        ("Capteur", age is not None and age <= settings.DATA_MAX_AGE_MINUTES * 60,
         "Aucune mesure reçue." if age is None else f"Dernière mesure il y a {timesince(derniere.dt)}."),
        ("Telegram", bool(settings.TELEGRAM_TOKEN and settings.TELEGRAM_CHAT_ID),
         "Configuré." if settings.TELEGRAM_TOKEN and settings.TELEGRAM_CHAT_ID else "Non configuré : aucune notification n'est envoyée."),
        ("Mode debug", not settings.DEBUG,
         "Désactivé." if not settings.DEBUG else "Activé : à désactiver en production."),
        ("Hôtes autorisés", '*' not in settings.ALLOWED_HOSTS,
         "Restreints." if '*' not in settings.ALLOWED_HOSTS else "Tous les hôtes sont acceptés : à restreindre en production."),
    ]
    return render(request, "DHT/gestion_securite.html", {
        "controles": controles,
        "tentatives": TentativeConnexion.objects.all()[:50],
        "suspects": suspects,
        "echecs_24h": echecs_24h,
        "seuil": SEUIL_ATTAQUE,
    })
