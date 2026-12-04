from django.urls import path

from . import views

urlpatterns = [
    path("trips/plan/", views.TripPlanView.as_view(), name="trip-plan"),
    path("stations/", views.FuelStationListView.as_view(), name="station-list"),
]
