"""REST API and map dashboard views for route optimization and system health check."""

from django.conf import settings
from django.db import connection
from django.views.generic import TemplateView
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.fuel_stations.models import FuelStation, GeocodingStatus
from apps.routing.serializers import (
    HealthCheckResponseSerializer,
    RouteOptimizeRequestSerializer,
    RouteOptimizeResponseSerializer,
)
from apps.routing.services.route_optimizer_service import optimize_route_journey


class MapView(TemplateView):
    """Render interactive Leaflet dashboard with configurable basemap tile settings."""

    template_name = "map/index.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["map_tile_config"] = {
            "tile_url": settings.MAP_TILE_URL,
            "attribution": settings.MAP_TILE_ATTRIBUTION,
            "subdomains": settings.MAP_TILE_SUBDOMAINS,
            "max_zoom": settings.MAP_TILE_MAX_ZOOM,
        }
        return context


class HealthCheckView(APIView):
    """Verify database, fuel station dataset, and cache readiness."""

    @extend_schema(
        summary="Health check",
        description="Returns database connectivity, fuel station counts, and cache configuration status.",
        responses={200: HealthCheckResponseSerializer},
    )
    def get(self, request):
        db_ok = True
        db_error = None
        total_stations = 0
        geocoded_stations = 0

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            total_stations = FuelStation.objects.count()
            geocoded_stations = FuelStation.objects.filter(
                geocoding_status=GeocodingStatus.MATCHED,
                latitude__isnull=False,
                longitude__isnull=False,
            ).count()
        except Exception as exc:
            db_ok = False
            db_error = str(exc)

        payload = {
            "status": "healthy" if db_ok else "degraded",
            "database": {
                "connected": db_ok,
                "vendor": connection.vendor,
                "postgis_mode": settings.USE_POSTGIS,
                "error": db_error,
            },
            "fuel_stations": {
                "total_records": total_stations,
                "geocoded_records": geocoded_stations,
            },
            "cache": {
                "backend": settings.CACHE_BACKEND,
                "route_ttl_seconds": settings.ROUTE_CACHE_TTL_SECONDS,
            },
        }
        http_status = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(payload, status=http_status)


class RouteOptimizeView(APIView):
    """Compute driving route and globally optimal fuel stop plan inside the USA."""

    @extend_schema(
        summary="Optimize fuel stops along a US driving route",
        description=(
            "Accepts a US origin and destination (address or coordinates), fetches the actual "
            "driving route via OSRM, discovers corridor stations from the imported CSV dataset, "
            "and uses Dynamic Programming to find the globally minimum-cost fuel plan under a "
            "500-mile max range and 10 MPG fuel efficiency model."
        ),
        request=RouteOptimizeRequestSerializer,
        responses={200: RouteOptimizeResponseSerializer},
        examples=[
            OpenApiExample(
                "Dallas to Houston (Address)",
                value={
                    "origin": {"address": "Dallas, TX, USA"},
                    "destination": {"address": "Houston, TX, USA"},
                },
                request_only=True,
            ),
            OpenApiExample(
                "Los Angeles to Chicago (Coordinates)",
                value={
                    "origin": {"latitude": 34.0522, "longitude": -118.2437},
                    "destination": {"latitude": 41.8781, "longitude": -87.6298},
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = RouteOptimizeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        result = optimize_route_journey(
            origin_input=data["origin"],
            destination_input=data["destination"],
            corridor_miles=data.get("corridor_miles"),
        )
        return Response(result, status=status.HTTP_200_OK)
