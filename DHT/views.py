from django.conf import settings
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from .models import Comment, Incident, Operator


def test(request):
    return HttpResponse("amine bouchadad , elmalki mohamed")


def dashboard(request):
    config = {
        'min_temp': settings.COLD_CHAIN_MIN_TEMP,
        'max_temp': settings.COLD_CHAIN_MAX_TEMP,
        'max_age_minutes': settings.DATA_MAX_AGE_MINUTES,
    }
    return render(request, "DHT/dashboard.html", {'config': config})


def incidents(request):
    rows = Incident.objects.annotate(messages=Count('comments'))
    return render(request, "DHT/incidents.html", {'incidents': rows})


def incident_detail(request, pk):
    incident = get_object_or_404(Incident, pk=pk)
    invited = Operator.objects.filter(level__lte=incident.level)
    error = None
    text = ''

    if request.method == 'POST':
        text = request.POST.get('text', '').strip()
        try:
            author = invited.get(pk=int(request.POST.get('author', '')))
        except (ValueError, Operator.DoesNotExist):
            author = None

        if author is None:
            error = "Seul un opérateur invité sur cet incident peut commenter."
        elif not text:
            error = "Le message est vide."
        else:
            Comment.objects.create(incident=incident, author=author, text=text[:2000])
            return redirect('incident', pk=pk)

    return render(request, "DHT/incident.html", {
        'incident': incident,
        'comments': incident.comments.select_related('author'),
        'invited': invited,
        'error': error,
        'text': text,
    }, status=400 if error else 200)
