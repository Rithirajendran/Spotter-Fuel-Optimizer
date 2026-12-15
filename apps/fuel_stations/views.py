"""REST API views for listing and retrieving fuel stations."""

from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics

from apps.fuel_stations.models import FuelStation
from apps.fuel_stations.serializers import FuelStationSerializer


@extend_schema(
    summary="List fuel stations",
    description="Paginated list of US fuel stations imported from the assessment CSV, filterable by state, city, geocoding status, and search term.",
    parameters=[
        OpenApiParameter(name="state", type=str, description="Two-letter US state code (e.g. TX)"),
        OpenApiParameter(name="city", type=str, description="Case-insensitive city substring filter"),
        OpenApiParameter(name="geocoding_status", type=str, description="Filter by geocoding status (matched, pending, unmatched, tie, failed)"),
        OpenApiParameter(name="source_station_id", type=int, description="Original OPIS Truckstop ID"),
        OpenApiParameter(name="search", type=str, description="Search in station name, address, or city"),
    ],
)
class FuelStationListView(generics.ListAPIView):
    """List US fuel stations with filtering and pagination."""

    serializer_class = FuelStationSerializer

    def get_queryset(self):
        queryset = FuelStation.objects.all()
        params = self.request.query_params

        state = params.get("state")
        if state:
            queryset = queryset.filter(state=state.strip().upper())

        city = params.get("city")
        if city:
            queryset = queryset.filter(city__icontains=city.strip())

        geocoding_status = params.get("geocoding_status")
        if geocoding_status:
            queryset = queryset.filter(geocoding_status=geocoding_status.strip().lower())

        source_station_id = params.get("source_station_id")
        if source_station_id and source_station_id.isdigit():
            queryset = queryset.filter(source_station_id=int(source_station_id))

        search = params.get("search")
        if search:
            term = search.strip()
            queryset = queryset.filter(
                Q(station_name__icontains=term)
                | Q(address__icontains=term)
                | Q(city__icontains=term)
            )

        return queryset


@extend_schema(
    summary="Retrieve a fuel station",
    description="Retrieve details for a single fuel station record by database primary key.",
)
class FuelStationDetailView(generics.RetrieveAPIView):
    """Retrieve single fuel station by ID."""

    queryset = FuelStation.objects.all()
    serializer_class = FuelStationSerializer
