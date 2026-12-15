"""Abstract provider interfaces for routing and location geocoding."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RouteResult:
    """Normalized driving route returned by a RoutingProvider."""

    origin_latitude: float
    origin_longitude: float
    destination_latitude: float
    destination_longitude: float
    distance_meters: float
    distance_miles: float
    duration_seconds: float
    duration_minutes: float
    geometry: dict[str, Any]  # GeoJSON LineString {"type": "LineString", "coordinates": [[lon, lat], ...]}
    provider: str


@dataclass(frozen=True)
class GeocodedLocation:
    """Normalized geocoded location returned by a LocationGeocoderProvider."""

    latitude: float
    longitude: float
    display_name: str
    provider: str
    cached: bool = False


class RoutingProvider(ABC):
    """Interface allowing OSRM to be replaced without touching optimization logic."""

    provider_name: str = "base"

    @abstractmethod
    def get_route(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> tuple[RouteResult, int]:
        """
        Compute a driving route between origin and destination.

        Returns (RouteResult, external_api_calls_made).
        """


class LocationGeocoderProvider(ABC):
    """Interface for forward geocoding human-readable US locations."""

    provider_name: str = "base"

    @abstractmethod
    def geocode_address(self, address: str) -> GeocodedLocation:
        """Resolve a human-readable US address string to coordinates."""
