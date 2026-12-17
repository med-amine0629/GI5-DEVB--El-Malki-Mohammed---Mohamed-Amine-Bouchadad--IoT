from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Comment, Incident, Operateur


def test(request):
    return HttpResponse("amine bouchadad , elmalki mohamed")


def profil_de(request):
    return Operateur.objects.filter(user=request.user).select_related('user').first()


@login_required
def dashboard(request):
    config = {
        'min_temp': settings.COLD_CHAIN_MIN_TEMP,
        'max_temp': settings.COLD_CHAIN_MAX_TEMP,
        'max_age_minutes': settings.DATA_MAX_AGE_MINUTES,
        'sensor_temp_min': settings.SENSOR_TEMP_LIMITS[0],
        'sensor_temp_max': settings.SENSOR_TEMP_LIMITS[1],
        'sensor_hum_min': settings.SENSOR_HUM_LIMITS[0],
        'sensor_hum_max': settings.SENSOR_HUM_LIMITS[1],
    }
    return render(request, "DHT/dashboard.html", {'config': config, 'profil': profil_de(request)})


@login_required
def incidents(request):
    profil = profil_de(request)
    if profil is None:
        return HttpResponseForbidden("Profil requis")

    return render(request, "DHT/incidents.html", {
        'incidents': Incident.objects.annotate(messages=Count('comments')),
        'ouverts': Incident.objects.filter(en_cours=True).count(),
        'clotures': Incident.objects.filter(en_cours=False).count(),
        'profil': profil,
    })


@login_required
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
        'role': Operateur.Role(role).label,
        'qui': operateurs[role].user.username if role in operateurs else '',
        'fait': getattr(incident, f"ack{n}"),
        'invite': n <= incident.level,
        'message': getattr(incident, f"message{n}"),
        'moi': n == profil.niveau,
    } for role, n in Operateur.NIVEAUX.items()]

    return render(request, "DHT/incident.html", {
        'incident': incident,
        'comments': incident.comments.select_related('author__user'),
        'invites': invites,
        'peut_commenter': peut_commenter,
        'acquittements': acquittements,
        'deja_acquitte': getattr(incident, f"ack{profil.niveau}"),
        'profil': profil,
        'error': error,
        'text': text,
    }, status=400 if error else 200)


@login_required
@require_POST
def acquitter(request, pk):
    profil = profil_de(request)
    if profil is None:
        return HttpResponseForbidden("Profil requis")

    incident = get_object_or_404(Incident, pk=pk)
    # Le rôle vient du serveur, jamais d'un champ du formulaire
    n = profil.niveau
    ack, msg = f"ack{n}", f"message{n}"
    if getattr(incident, ack):
        return HttpResponseForbidden("Incident déjà acquitté par ce rôle")

    setattr(incident, ack, True)
    setattr(incident, msg, request.POST.get("message", "")[:2000])
    incident.save(update_fields=[ack, msg])
    return redirect("incident", pk=pk)
