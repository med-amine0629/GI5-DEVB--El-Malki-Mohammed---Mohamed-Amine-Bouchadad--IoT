from django.http import HttpResponse
from django.shortcuts import render


def test(request):
    return HttpResponse("amine bouchadad , elmalki mohamed")


def dashboard(request):
    return render(request, "DHT/dashboard.html")