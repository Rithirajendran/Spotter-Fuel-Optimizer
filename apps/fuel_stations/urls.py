"""URL routes for fuel stations API."""

from django.urls import path
from apps.fuel_stations.views import FuelStationDetailView, FuelStationListView

urlpatterns = [
    path("fuel-stations/", FuelStationListView.as_view(), name="fuel-station-list"),
    path("fuel-stations/<int:pk>/", FuelStationDetailView.as_view(), name="fuel-station-detail"),
]
