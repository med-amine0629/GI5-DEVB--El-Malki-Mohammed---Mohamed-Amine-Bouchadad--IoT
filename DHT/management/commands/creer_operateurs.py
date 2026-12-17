from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from DHT.models import Operateur

COMPTES = [
    ("tech", Operateur.Role.TECH, "Technicien", "Frigo"),
    ("manager", Operateur.Role.MANAGER, "Responsable", "Frigo"),
    ("ceo", Operateur.Role.CEO, "Directeur", "Général"),
]


class Command(BaseCommand):
    help = "Crée les comptes tech, manager et ceo avec leur profil Operateur (données fictives)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            help="Mot de passe commun aux trois comptes. Sans cet argument, aucun mot de passe "
                 "n'est utilisable : utiliser ensuite manage.py changepassword <compte>.")

    def handle(self, *args, **options):
        User = get_user_model()
        for username, role, prenom, nom in COMPTES:
            if Operateur.objects.filter(role=role).exists():
                self.stdout.write(f"{username}: un profil {role} existe déjà, ignoré")
                continue
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"first_name": prenom, "last_name": nom, "email": f"{username}@example.com"})
            if created:
                if options["password"]:
                    user.set_password(options["password"])
                else:
                    user.set_unusable_password()
                user.save()
            Operateur.objects.create(user=user, role=role, telephone="0600000000")
            self.stdout.write(f"{username}: profil {role} créé")
