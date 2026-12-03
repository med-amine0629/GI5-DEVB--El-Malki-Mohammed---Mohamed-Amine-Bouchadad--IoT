from django.urls import path

from . import views
from . import api

urlpatterns = [
    path("", views.dashboard, name='dashboard'),
    path("test/", views.test),
    path("api/get", api.Dlist, name='get'),
    path("api/latest", api.Dlatest, name='latest'),
    path("api/post", api.Dhtviews.as_view(), name='post'),
    path("api/led", api.led, name='led'),
]