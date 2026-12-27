from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .models import Comment, Incident, Operateur


def test(request):
    return HttpResponse("amine bouchadad , elmalki mohamed")


def profil_de(request):
    return Operateur.objects.filter(user=request.user).select_related('user').first()


def interdit_a_l_admin(view):
    """L'administrateur gère les comptes et la sécurité : il n'a pas accès aux mesures ni aux incidents."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if request.user.is_superuser:
            if request.method != 'GET':
                return HttpResponseForbidden("Réservé aux opérateurs")
            if view.__name__ != 'dashboard':  # le tableau de bord est la page d'arrivée après la connexion
                messages.error(request, "Cette page est réservée aux opérateurs.")
            return redirect('gestion_utilisateurs')
        return view(request, *args, **kwargs)
    return wrapper


@interdit_a_l_admin
def dashboard(request):
    config = {
        'min_temp': settings.COLD_CHAIN_MIN_TEMP,
        'max_temp': settings.COLD_CHAIN_MAX_TEMP,
        'max_age_minutes': settings.DATA_MAX_AGE_MINUTES,
        'incident_max_hours': settings.INCIDENT_MAX_HOURS,
        'sensor_temp_min': settings.SENSOR_TEMP_LIMITS[0],
        'sensor_temp_max': settings.SENSOR_TEMP_LIMITS[1],
        'sensor_hum_min': settings.SENSOR_HUM_LIMITS[0],
        'sensor_hum_max': settings.SENSOR_HUM_LIMITS[1],
    }
    return render(request, "DHT/dashboard.html", {'config': config, 'profil': profil_de(request)})


@interdit_a_l_admin
def incidents(request):
    profil = profil_de(request)
    if profil is None:
        return HttpResponseForbidden("Profil requis")

    # Filtres : état et période de début (?etat=ouverts|clotures&du=AAAA-MM-JJ&au=AAAA-MM-JJ)
    # Le comptage annule le tri par défaut du modèle : on le redemande (plus récent d'abord)
    liste = Incident.objects.annotate(messages=Count('comments')).order_by('-debut')
    etat = request.GET.get('etat', '')
    if etat == 'ouverts':
        liste = liste.filter(en_cours=True)
    elif etat == 'clotures':
        liste = liste.filter(en_cours=False)
    else:
        etat = ''
    du = au = None
    try:
        du = parse_date(request.GET.get('du', ''))
        au = parse_date(request.GET.get('au', ''))
    except ValueError:
        pass  # date impossible (30 février) : on ignore le filtre
    if du:
        liste = liste.filter(debut__date__gte=du)
    if au:
        liste = liste.filter(debut__date__lte=au)

    return render(request, "DHT/incidents.html", {
        'incidents': liste,
        'ouverts': Incident.objects.filter(en_cours=True).count(),
        'clotures': Incident.objects.filter(en_cours=False).count(),
        'profil': profil,
        'etat': etat,
        'du': du.isoformat() if du else '',
        'au': au.isoformat() if au else '',
        'filtre': bool(etat or du or au),
        'limite_heures': settings.INCIDENT_MAX_HOURS,
    })


@interdit_a_l_admin
def incident_detail(request, pk):
    profil = profil_de(request)
    if profil is None:
        return HttpResponseForbidden("Profil requis")

    incident = get_object_or_404(Incident, pk=pk)
    invites = Operateur.objects.filter(
        role__in=Operateur.roles_jusqua(incident.level)).select_related('user')
    peut_commenter = profil.niveau <= incident.level
    error = None
    text = ''

    if request.method == 'POST':
        text = request.POST.get('text', '').strip()
        if not peut_commenter:
            error = "Vous n'êtes pas encore invité sur cet incident."
        elif not text:
            error = "Le message est vide."
        else:
            # L'auteur est toujours le compte connecté, jamais une valeur envoyée par le navigateur
            Comment.objects.create(incident=incident, author=profil, text=text[:2000])
            return redirect('incident', pk=pk)

    operateurs = {o.role: o for o in Operateur.objects.select_related('user')}
    acquittements = [{
        'niveau': n,
        'role': Operateur.Role(role).label,
        'qui': operateurs[role].user.username if role in operateurs else '',
        'fait': getattr(incident, f"ack{n}"),
        'invite': n <= incident.level,
        'message': getattr(incident, f"message{n}"),
        'quand': getattr(incident, f"ack{n}_at"),
        'par': getattr(incident, f"ack{n}_par"),
        'moi': n == profil.niveau,
    } for role, n in Operateur.NIVEAUX.items()]

    return render(request, "DHT/incident.html", {
        'incident': incident,
        'comments': incident.comments.select_related('author__user'),
        'invites': invites,
        'peut_commenter': peut_commenter,
        'acquittements': acquittements,
        'profil': profil,
        'limite_heures': settings.INCIDENT_MAX_HOURS,
        'error': error,
        'text': text,
    }, status=400 if error else 200)


@interdit_a_l_admin
@require_POST
def acquitter(request, pk):
    profil = profil_de(request)
    incident = get_object_or_404(Incident, pk=pk)

    if profil is None:
        return HttpResponseForbidden("Profil requis")
    # Le rôle vient du serveur, jamais d'un champ du formulaire
    n = profil.niveau

    ack, msg = f"ack{n}", f"message{n}"
    if getattr(incident, ack):
        return HttpResponseForbidden("Incident déjà acquitté par ce rôle")

    role = Operateur.Role(Operateur.role_du_niveau(n)).label
    par = f"{request.user.username} ({role})"
    setattr(incident, ack, True)
    setattr(incident, msg, request.POST.get("message", "")[:2000])
    setattr(incident, f"ack{n}_at", timezone.now())
    setattr(incident, f"ack{n}_par", par)
    incident.save(update_fields=[ack, msg, f"ack{n}_at", f"ack{n}_par"])
    # Le chat sert de journal : qui a acquitté, quand (le message est horodaté)
    Comment.objects.create(incident=incident, text=f"{role} : acquitté par {par}.")
    return redirect("incident", pk=pk)
