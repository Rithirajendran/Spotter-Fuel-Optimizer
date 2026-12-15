"""Cached routing service wrapping configurable RoutingProvider."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from apps.routing.clients.base import RouteResult, RoutingProvider
from apps.routing.clients.osrm import OSRMClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CachedRouteResponse:
    """Route result paired with caching and external API call telemetry."""

    route: RouteResult
    cached: bool
    routing_api_calls: int


def build_route_cache_key(
    provider_name: str,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
) -> str:
    """Normalized deterministic cache key (5 decimal places ~ 1.1 meter precision)."""
    return (
        f"route:v1:{provider_name}:"
        f"{origin_lat:.5f},{origin_lon:.5f}:"
        f"{dest_lat:.5f},{dest_lon:.5f}"
    )


def get_driving_route(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    provider: RoutingProvider | None = None,
) -> CachedRouteResponse:
    """Fetch a driving route from cache or external routing provider (1 call uncached, 0 cached)."""
    routing_client = provider or OSRMClient()
    cache_key = build_route_cache_key(
        routing_client.provider_name,
        origin_lat,
        origin_lon,
        dest_lat,
        dest_lon,
    )

    cached_payload = cache.get(cache_key)
    if cached_payload is not None:
        logger.info("Route cache HIT for %s", cache_key)
        return CachedRouteResponse(
            route=RouteResult(**cached_payload),
            cached=True,
            routing_api_calls=0,
        )

    logger.info("Route cache MISS for %s; querying %s", cache_key, routing_client.provider_name)
    route_result, api_calls = routing_client.get_route(
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        dest_lat=dest_lat,
        dest_lon=dest_lon,
    )

    cache.set(
        cache_key,
        {
            "origin_latitude": route_result.origin_latitude,
            "origin_longitude": route_result.origin_longitude,
            "destination_latitude": route_result.destination_latitude,
            "destination_longitude": route_result.destination_longitude,
            "distance_meters": route_result.distance_meters,
            "distance_miles": route_result.distance_miles,
            "duration_seconds": route_result.duration_seconds,
            "duration_minutes": route_result.duration_minutes,
            "geometry": route_result.geometry,
            "provider": route_result.provider,
        },
        timeout=settings.ROUTE_CACHE_TTL_SECONDS,
    )

    return CachedRouteResponse(
        route=route_result,
        cached=False,
        routing_api_calls=api_calls,
    )
