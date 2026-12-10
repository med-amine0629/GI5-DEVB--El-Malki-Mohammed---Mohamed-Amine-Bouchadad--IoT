from django.urls import path

from . import views
from . import api

urlpatterns = [
    path("", views.dashboard, name='dashboard'),
    path("incidents/", views.incidents, name='incidents'),
    path("incidents/<int:pk>/", views.incident_detail, name='incident'),
    path("test/", views.test),
    path("api/get", api.Dlist, name='get'),
    path("api/latest", api.Dlatest, name='latest'),
    path("api/post", api.Dhtviews.as_view(), name='post'),
    path("api/led", api.led, name='led'),
    path("api/status", api.status, name='status'),
    path("api/history", api.history, name='history'),
    path("api/export.csv", api.export_csv, name='export_csv'),
]
