"""Nominatim forward location geocoder complying with OSM usage policy."""

from __future__ import annotations

import hashlib
import logging
import threading
import time

import requests
from django.conf import settings
from django.core.cache import cache

from apps.common.exceptions import LocationGeocodingError, RoutingServiceError
from apps.routing.clients.base import GeocodedLocation, LocationGeocoderProvider

logger = logging.getLogger(__name__)

_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TS = 0.0


def _normalize_query(text: str) -> str:
    return " ".join(text.strip().lower().split())


class NominatimClient(LocationGeocoderProvider):
    """
    Rate-limited, cached Nominatim client for single-location user queries.

    Enforces custom User-Agent, >=1.1s request spacing, and Django caching.
    """

    provider_name = "nominatim"

    def __init__(
        self,
        base_url: str | None = None,
        user_agent: str | None = None,
        rate_limit_seconds: float | None = None,
        timeout_seconds: float | None = None,
        session: requests.Session | None = None,
    ):
        self.base_url = (base_url or settings.NOMINATIM_BASE_URL).rstrip("/")
        self.user_agent = user_agent or settings.NOMINATIM_USER_AGENT
        self.rate_limit_seconds = (
            rate_limit_seconds
            if rate_limit_seconds is not None
            else settings.NOMINATIM_RATE_LIMIT_SECONDS
        )
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.NOMINATIM_TIMEOUT_SECONDS
        )
        self.session = session or requests.Session()

    def _respect_rate_limit(self) -> None:
        global _LAST_REQUEST_TS
        with _RATE_LOCK:
            now = time.monotonic()
            elapsed = now - _LAST_REQUEST_TS
            if _LAST_REQUEST_TS > 0 and elapsed < self.rate_limit_seconds:
                time.sleep(self.rate_limit_seconds - elapsed)
            _LAST_REQUEST_TS = time.monotonic()

    def _cache_key(self, normalized_query: str) -> str:
        digest = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()[:24]
        return f"geocode:v1:{self.provider_name}:{digest}"

    def geocode_address(self, address: str) -> GeocodedLocation:
        normalized = _normalize_query(address)
        if not normalized:
            raise LocationGeocodingError("Address cannot be empty.")

        cache_key = self._cache_key(normalized)
        cached_val = cache.get(cache_key)
        if cached_val is not None:
            return GeocodedLocation(
                latitude=cached_val["latitude"],
                longitude=cached_val["longitude"],
                display_name=cached_val["display_name"],
                provider=self.provider_name,
                cached=True,
            )

        self._respect_rate_limit()
        url = f"{self.base_url}/search"
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        params = {
            "q": address.strip(),
            "format": "jsonv2",
            "limit": 1,
            "addressdetails": 1,
        }

        try:
            resp = self.session.get(
                url,
                params=params,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise RoutingServiceError(
                detail="Location geocoding service timed out or was unreachable.",
                code="geocoder_unavailable",
            ) from exc
        except requests.RequestException as exc:
            raise LocationGeocodingError(f"Geocoding request failed: {exc}") from exc

        if resp.status_code == 429:
            raise RoutingServiceError(
                detail="Location geocoding rate limit exceeded.",
                code="geocoder_rate_limited",
            )
        if resp.status_code >= 400:
            raise LocationGeocodingError(
                f"Location geocoder returned HTTP {resp.status_code}."
            )

        try:
            results = resp.json()
        except ValueError as exc:
            raise LocationGeocodingError("Location geocoder returned invalid JSON.") from exc

        if not isinstance(results, list) or not results:
            raise LocationGeocodingError(
                f"Could not find coordinates for location: '{address.strip()}'."
            )

        top = results[0]
        try:
            lat = float(top["lat"])
            lon = float(top["lon"])
        except (KeyError, ValueError, TypeError) as exc:
            raise LocationGeocodingError("Geocoder response missing valid coordinates.") from exc

        display_name = str(top.get("display_name") or address.strip())
        cache.set(
            cache_key,
            {"latitude": lat, "longitude": lon, "display_name": display_name},
            timeout=settings.GEOCODE_CACHE_TTL_SECONDS,
        )
        return GeocodedLocation(
            latitude=lat,
            longitude=lon,
            display_name=display_name,
            provider=self.provider_name,
            cached=False,
        )

    def geocode_us_city_state(self, city: str, state: str) -> GeocodedLocation | None:
        """Structured single-city fallback query restricted to the United States."""
        query = f"{city.strip()}, {state.strip().upper()}, USA"
        try:
            return self.geocode_address(query)
        except LocationGeocodingError:
            return None
