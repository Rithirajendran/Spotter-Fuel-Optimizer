"""DRF serializers for route optimization and health check endpoints."""

from rest_framework import serializers


class LocationInputSerializer(serializers.Serializer):
    """Accepts either a human-readable US address or numeric latitude/longitude coordinates."""

    address = serializers.CharField(
        required=False,
        allow_blank=False,
        max_length=255,
        help_text="Human-readable US location (e.g., 'Dallas, TX, USA').",
    )
    latitude = serializers.FloatField(
        required=False,
        min_value=-90.0,
        max_value=90.0,
        help_text="WGS84 latitude in decimal degrees [-90, 90].",
    )
    longitude = serializers.FloatField(
        required=False,
        min_value=-180.0,
        max_value=180.0,
        help_text="WGS84 longitude in decimal degrees [-180, 180].",
    )

    def validate(self, attrs):
        has_address = bool(attrs.get("address", "").strip())
        has_lat = "latitude" in attrs
        has_lon = "longitude" in attrs

        if has_lat != has_lon:
            raise serializers.ValidationError(
                "Both 'latitude' and 'longitude' must be provided together."
            )

        if not has_address and not (has_lat and has_lon):
            raise serializers.ValidationError(
                "Provide either 'address' or both 'latitude' and 'longitude'."
            )

        return attrs


class RouteOptimizeRequestSerializer(serializers.Serializer):
    """Input payload for POST /api/v1/route/optimize/."""

    origin = LocationInputSerializer(required=True)
    destination = LocationInputSerializer(required=True)
    corridor_miles = serializers.FloatField(
        required=False,
        min_value=1.0,
        max_value=100.0,
        help_text="Optional search corridor width around route in miles (default: 25.0).",
    )


class RouteOptimizeResponseSerializer(serializers.Serializer):
    """OpenAPI schema representation for successful route optimization response."""

    success = serializers.BooleanField()
    route = serializers.DictField()
    vehicle = serializers.DictField()
    fuel_stops = serializers.ListField(child=serializers.DictField())
    fuel_summary = serializers.DictField()
    optimization = serializers.DictField()
    map = serializers.DictField()
    metadata = serializers.DictField()


class HealthCheckResponseSerializer(serializers.Serializer):
    """OpenAPI schema representation for health check response."""

    status = serializers.CharField()
    database = serializers.DictField()
    fuel_stations = serializers.DictField()
    cache = serializers.DictField()
