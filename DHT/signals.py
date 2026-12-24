from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from .models import TentativeConnexion


def adresse_ip(request):
    if request is None:
        return None
    # Derrière un proxy (PythonAnywhere), l'adresse du client est dans X-Forwarded-For
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
    return forwarded or request.META.get('REMOTE_ADDR') or None


def enregistrer(username, request, succes):
    try:
        TentativeConnexion.objects.create(username=(username or '')[:150], ip=adresse_ip(request), succes=succes)
    except Exception:
        pass  # le journal ne doit jamais empêcher une connexion


@receiver(user_login_failed)
def connexion_echouee(sender, credentials, request=None, **kwargs):
    enregistrer(credentials.get('username'), request, False)


@receiver(user_logged_in)
def connexion_reussie(sender, request, user, **kwargs):
    enregistrer(user.get_username(), request, True)
