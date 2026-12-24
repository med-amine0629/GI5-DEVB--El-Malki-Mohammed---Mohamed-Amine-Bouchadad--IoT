from django.conf import settings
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


def peut_voir_incidents(request, profil):
    """Un opérateur (avec profil) ou un administrateur."""
    return profil is not None or request.user.is_superuser


@login_required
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


@login_required
def incidents(request):
    profil = profil_de(request)
    if not peut_voir_incidents(request, profil):
        return HttpResponseForbidden("Profil requis")

    # Filtres : état et période de début (?etat=ouverts|clotures&du=AAAA-MM-JJ&au=AAAA-MM-JJ)
    liste = Incident.objects.annotate(messages=Count('comments'))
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


@login_required
def incident_detail(request, pk):
    profil = profil_de(request)
    if not peut_voir_incidents(request, profil):
        return HttpResponseForbidden("Profil requis")

    admin = request.user.is_superuser
    incident = get_object_or_404(Incident, pk=pk)
    invites = Operateur.objects.filter(
        role__in=Operateur.roles_jusqua(incident.level)).select_related('user')
    # Un administrateur peut écrire à tout moment
    peut_commenter = admin or (profil is not None and profil.niveau <= incident.level)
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
            if profil is not None:
                Comment.objects.create(incident=incident, author=profil, text=text[:2000])
            else:
                Comment.objects.create(incident=incident, auteur_admin=request.user.username, text=text[:2000])
            return redirect('incident', pk=pk)

    operateurs = {o.role: o for o in Operateur.objects.select_related('user')}
    mon_niveau = profil.niveau if profil else None
    acquittements = [{
        'niveau': n,
        'role': Operateur.Role(role).label,
        'qui': operateurs[role].user.username if role in operateurs else '',
        'fait': getattr(incident, f"ack{n}"),
        'invite': n <= incident.level,
        'message': getattr(incident, f"message{n}"),
        'quand': getattr(incident, f"ack{n}_at"),
        'par': getattr(incident, f"ack{n}_par"),
        'moi': n == mon_niveau,
        # L'administrateur peut acquitter à la place d'un rôle invité
        'admin_peut': admin and n <= incident.level and not getattr(incident, f"ack{n}"),
    } for role, n in Operateur.NIVEAUX.items()]

    return render(request, "DHT/incident.html", {
        'incident': incident,
        'comments': incident.comments.select_related('author__user'),
        'invites': invites,
        'peut_commenter': peut_commenter,
        'acquittements': acquittements,
        'profil': profil,
        'admin': admin,
        'limite_heures': settings.INCIDENT_MAX_HOURS,
        'error': error,
        'text': text,
    }, status=400 if error else 200)


@login_required
@require_POST
def acquitter(request, pk):
    profil = profil_de(request)
    incident = get_object_or_404(Incident, pk=pk)

    if profil is not None:
        # Le rôle vient du serveur, jamais d'un champ du formulaire
        n = profil.niveau
        prefixe = ""
    elif request.user.is_superuser:
        # L'administrateur choisit le niveau, validé ici : 1 à 3 et déjà invité
        try:
            n = int(request.POST.get("niveau", ""))
        except ValueError:
            return HttpResponseForbidden("Niveau invalide")
        if n not in Operateur.NIVEAUX.values() or n > incident.level:
            return HttpResponseForbidden("Ce niveau n'est pas invité sur cet incident")
        prefixe = f"(acquitté par l'administrateur {request.user.username}) "
    else:
        return HttpResponseForbidden("Profil requis")

    ack, msg = f"ack{n}", f"message{n}"
    if getattr(incident, ack):
        return HttpResponseForbidden("Incident déjà acquitté par ce rôle")

    role = Operateur.Role(Operateur.role_du_niveau(n)).label
    par = f"{request.user.username} (administrateur)" if profil is None else f"{request.user.username} ({role})"
    setattr(incident, ack, True)
    setattr(incident, msg, (prefixe + request.POST.get("message", ""))[:2000])
    setattr(incident, f"ack{n}_at", timezone.now())
    setattr(incident, f"ack{n}_par", par)
    incident.save(update_fields=[ack, msg, f"ack{n}_at", f"ack{n}_par"])
    # Le chat sert de journal : qui a acquitté, quand (le message est horodaté)
    Comment.objects.create(incident=incident, text=f"{role} : acquitté par {par}.")
    return redirect("incident", pk=pk)
