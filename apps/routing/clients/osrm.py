"""OSRM driving route client with retries, timeouts, and strict error handling."""

from __future__ import annotations

import logging
import time
from typing import Any

import requests
from django.conf import settings

from apps.common.constants import METERS_PER_MILE
from apps.common.exceptions import NoRouteFoundError, RoutingServiceError
from apps.routing.clients.base import RouteResult, RoutingProvider

logger = logging.getLogger(__name__)

RETRYABLE_HTTP_STATUSES = {429, 502, 503, 504}


class OSRMClient(RoutingProvider):
    """Client for the public or self-hosted OSRM HTTP route API."""

    provider_name = "osrm"

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        session: requests.Session | None = None,
    ):
        self.base_url = (base_url or settings.OSRM_BASE_URL).rstrip("/")
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.OSRM_TIMEOUT_SECONDS
        )
        self.max_retries = (
            max_retries if max_retries is not None else settings.OSRM_MAX_RETRIES
        )
        self.session = session or requests.Session()

    def get_route(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> tuple[RouteResult, int]:
        url = (
            f"{self.base_url}/route/v1/driving/"
            f"{origin_lon},{origin_lat};{dest_lon},{dest_lat}"
        )
        params = {
            "geometries": "geojson",
            "overview": "full",
            "steps": "false",
            "alternatives": "false",
        }

        calls_made = 0
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            calls_made += 1
            try:
                response = self.session.get(url, params=params, timeout=self.timeout_seconds)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = exc
                logger.warning(
                    "OSRM request network/timeout error (attempt %d/%d): %s",
                    attempt + 1,
                    self.max_retries + 1,
                    exc,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (2 ** attempt))
                    continue
                raise RoutingServiceError(
                    detail="Routing service timed out or was unreachable.",
                    code="osrm_unavailable",
                ) from exc
            except requests.RequestException as exc:
                raise RoutingServiceError(
                    detail=f"Routing request failed: {exc}",
                    code="osrm_request_error",
                ) from exc

            if response.status_code in RETRYABLE_HTTP_STATUSES:
                logger.warning(
                    "OSRM returned HTTP %d (attempt %d/%d).",
                    response.status_code,
                    attempt + 1,
                    self.max_retries + 1,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (2 ** attempt))
                    continue
                if response.status_code == 429:
                    raise RoutingServiceError(
                        detail="Routing service rate limit exceeded. Please retry shortly.",
                        code="osrm_rate_limited",
                    )
                raise RoutingServiceError(
                    detail="Routing service is temporarily unavailable.",
                    code="osrm_unavailable",
                )

            try:
                payload: dict[str, Any] = response.json()
            except ValueError as exc:
                raise RoutingServiceError(
                    detail="Routing service returned malformed JSON.",
                    code="osrm_malformed_response",
                ) from exc

            osrm_code = payload.get("code")
            if response.status_code >= 400 or osrm_code != "Ok":
                message = payload.get("message") or f"OSRM error code: {osrm_code}"
                if osrm_code in {"NoRoute", "NoSegment"}:
                    raise NoRouteFoundError(detail=f"OSRM could not find a route ({osrm_code}): {message}")
                if osrm_code in {"InvalidQuery", "InvalidValue", "InvalidUrl", "InvalidOptions"}:
                    raise RoutingServiceError(
                        detail=f"Invalid routing query ({osrm_code}): {message}",
                        code="osrm_invalid_query",
                    )
                raise RoutingServiceError(
                    detail=f"Routing service error ({osrm_code or response.status_code}): {message}",
                    code="osrm_error",
                )

            routes = payload.get("routes")
            if not isinstance(routes, list) or not routes:
                raise RoutingServiceError(
                    detail="Routing service returned no route entries.",
                    code="osrm_malformed_response",
                )

            route = routes[0]
            geometry = route.get("geometry")
            distance_meters = route.get("distance")
            duration_seconds = route.get("duration")

            if (
                not isinstance(geometry, dict)
                or geometry.get("type") != "LineString"
                or not isinstance(geometry.get("coordinates"), list)
                or len(geometry["coordinates"]) < 2
                or distance_meters is None
                or duration_seconds is None
            ):
                raise RoutingServiceError(
                    detail="Routing service returned incomplete or invalid GeoJSON geometry.",
                    code="osrm_malformed_response",
                )

            dist_m = float(distance_meters)
            dur_s = float(duration_seconds)
            result = RouteResult(
                origin_latitude=origin_lat,
                origin_longitude=origin_lon,
                destination_latitude=dest_lat,
                destination_longitude=dest_lon,
                distance_meters=dist_m,
                distance_miles=dist_m / METERS_PER_MILE,
                duration_seconds=dur_s,
                duration_minutes=dur_s / 60.0,
                geometry={
                    "type": "LineString",
                    "coordinates": geometry["coordinates"],
                },
                provider=self.provider_name,
            )
            return result, calls_made

        raise RoutingServiceError(
            detail=f"Routing service failed after retries: {last_exc}",
            code="osrm_unavailable",
        )
