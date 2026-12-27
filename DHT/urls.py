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
    path("gestion/securite/", admin_views.securite, name="gestion_securite"),
    path("test/", views.test),
    path("api/get", api.Dlist, name='get'),
    path("api/latest", api.Dlatest, name='latest'),
    path("api/post", api.Dhtviews.as_view(), name='post'),
    path("api/led", api.led, name='led'),
    path("api/status", api.status, name='status'),
    path("api/history", api.history, name='history'),
    path("api/export.csv", api.export_csv, name='export_csv'),
]
