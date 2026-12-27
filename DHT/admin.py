from django.contrib import admin
from DHT import models

# La console ne sert qu'à gérer les comptes : l'administrateur n'a pas accès
# aux mesures ni aux incidents, donc ces modèles n'y sont pas enregistrés.
admin.site.register(models.Operateur)
