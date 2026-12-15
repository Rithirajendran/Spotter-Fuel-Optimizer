"""Django admin registrations for fuel stations."""

from django.contrib import admin
from apps.fuel_stations.models import FuelStation


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "source_station_id",
        "station_name",
        "city",
        "state",
        "retail_price",
        "geocoding_status",
        "geocoding_quality",
    )
    list_filter = ("state", "geocoding_status", "geocoding_quality")
    search_fields = ("source_station_id", "station_name", "address", "city")
    readonly_fields = ("record_hash", "created_at", "updated_at")
