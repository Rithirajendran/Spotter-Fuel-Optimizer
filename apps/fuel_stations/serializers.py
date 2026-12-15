"""Serializers for FuelStation REST endpoints."""

from rest_framework import serializers
from apps.fuel_stations.models import FuelStation


class FuelStationSerializer(serializers.ModelSerializer):
    """Full representation of a fuel station record."""

    retail_price = serializers.SerializerMethodField()

    class Meta:
        model = FuelStation
        fields = [
            "id",
            "source_station_id",
            "station_name",
            "address",
            "city",
            "state",
            "rack_id",
            "retail_price",
            "latitude",
            "longitude",
            "location",
            "geocoding_status",
            "geocoding_quality",
            "matched_address",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_retail_price(self, obj: FuelStation) -> float:
        return float(obj.retail_price)
