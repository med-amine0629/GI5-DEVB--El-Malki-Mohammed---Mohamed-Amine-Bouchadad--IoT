from django.contrib.auth import views as auth_views
from django.urls import path

from . import admin_views, views
from . import api

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="DHT/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", views.dashboard, name='dashboard'),
    path("incidents/", views.incidents, name='incidents'),
    path("incidents/<int:pk>/", views.incident_detail, name='incident'),
    path("incidents/<int:pk>/ack/", views.acquitter, name="ack"),
    path("gestion/utilisateurs/", admin_views.utilisateurs, name="gestion_utilisateurs"),
    path("gestion/utilisateurs/nouveau/", admin_views.utilisateur_form, name="gestion_utilisateur_nouveau"),
    path("gestion/utilisateurs/<int:pk>/", admin_views.utilisateur_form, name="gestion_utilisateur"),
    path("gestion/utilisateurs/<int:pk>/supprimer/", admin_views.utilisateur_supprimer, name="gestion_utilisateur_supprimer"),
    path("gestion/mesures/", admin_views.mesures, name="gestion_mesures"),
    path("gestion/securite/", admin_views.securite, name="gestion_securite"),
    path("gestion/mesures/nettoyer/", admin_views.mesures_nettoyer, name="gestion_mesures_nettoyer"),
    path("gestion/mesures/<int:pk>/supprimer/", admin_views.mesure_supprimer, name="gestion_mesure_supprimer"),
    path("incidents/<int:pk>/cloturer/", admin_views.incident_cloturer, name="incident_cloturer"),
    path("incidents/<int:pk>/annuler-ack/", admin_views.incident_annuler_ack, name="incident_annuler_ack"),
    path("incidents/<int:pk>/supprimer/", admin_views.incident_supprimer, name="incident_supprimer"),
    path("incidents/<int:pk>/commentaires/<int:comment_pk>/supprimer/", admin_views.commentaire_supprimer, name="commentaire_supprimer"),
    path("test/", views.test),
    path("api/get", api.Dlist, name='get'),
    path("api/latest", api.Dlatest, name='latest'),
    path("api/post", api.Dhtviews.as_view(), name='post'),
    path("api/led", api.led, name='led'),
    path("api/status", api.status, name='status'),
    path("api/history", api.history, name='history'),
    path("api/export.csv", api.export_csv, name='export_csv'),
]
