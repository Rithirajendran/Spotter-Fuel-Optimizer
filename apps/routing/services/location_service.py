"""Location input resolution and US geographic boundary validation."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from django.conf import settings

from apps.common.boundaries import get_us_boundary_index
from apps.common.exceptions import LocationGeocodingError, OutsideUSBoundsError
from apps.routing.clients.base import LocationGeocoderProvider
from apps.routing.clients.nominatim import NominatimClient


@dataclass(frozen=True)
class ResolvedLocation:
    """Validated US location with coordinates, state code, and input metadata."""

    latitude: float
    longitude: float
    state_code: str
    label: str
    input_type: str  # "address" or "coordinates"
    geocode_cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "state": self.state_code,
            "latitude": round(self.latitude, 6),
            "longitude": round(self.longitude, 6),
            "input_type": self.input_type,
        }


def get_location_geocoder() -> LocationGeocoderProvider:
    """Return configured forward geocoder provider."""
    provider = getattr(settings, "LOCATION_GEOCODER_PROVIDER", "nominatim")
    if provider == "nominatim":
        return NominatimClient()
    raise ValueError(f"Unsupported LOCATION_GEOCODER_PROVIDER: {provider}")


def resolve_and_validate_us_location(
    payload: dict[str, Any],
    role: str = "location",
    geocoder: LocationGeocoderProvider | None = None,
) -> ResolvedLocation:
    """
    Resolve either an address dict or coordinate dict and verify it lies within USA boundaries.
    """
    boundary_index = get_us_boundary_index()

    if "latitude" in payload and "longitude" in payload:
        lat = float(payload["latitude"])
        lon = float(payload["longitude"])

        if not (math.isfinite(lat) and math.isfinite(lon)):
            raise LocationGeocodingError(f"Invalid non-finite coordinates for {role}.")
        if not (-90.0 <= lat <= 90.0):
            raise LocationGeocodingError(f"Latitude for {role} must be between -90 and 90.")
        if not (-180.0 <= lon <= 180.0):
            raise LocationGeocodingError(f"Longitude for {role} must be between -180 and 180.")

        state_code = boundary_index.find_state(lat, lon)
        if not state_code:
            raise OutsideUSBoundsError(
                detail=(
                    f"The {role} coordinates ({lat:.5f}, {lon:.5f}) are outside the "
                    "geographic boundaries of the United States."
                )
            )

        return ResolvedLocation(
            latitude=lat,
            longitude=lon,
            state_code=state_code,
            label=f"{lat:.5f}, {lon:.5f} ({state_code})",
            input_type="coordinates",
            geocode_cached=False,
        )

    address = str(payload.get("address", "")).strip()
    if not address:
        raise LocationGeocodingError(
            f"Provide either 'address' or 'latitude' and 'longitude' for {role}."
        )

    client = geocoder or get_location_geocoder()
    geo = client.geocode_address(address)
    state_code = boundary_index.find_state(geo.latitude, geo.longitude)
    if not state_code:
        raise OutsideUSBoundsError(
            detail=(
                f"Resolved {role} '{geo.display_name}' ({geo.latitude:.5f}, {geo.longitude:.5f}) "
                "is outside the geographic boundaries of the United States."
            )
        )

    return ResolvedLocation(
        latitude=geo.latitude,
        longitude=geo.longitude,
        state_code=state_code,
        label=geo.display_name,
        input_type="address",
        geocode_cached=geo.cached,
    )
