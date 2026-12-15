"""End-to-end route and fuel stop optimization orchestrator."""

from __future__ import annotations

import logging
import time
from typing import Any

from django.conf import settings

from apps.common.exceptions import NoRouteFoundError
from apps.fuel_stations.services.spatial import discover_stations_along_route
from apps.optimization.algorithms.dynamic_programming import optimize_fuel_stops_dp
from apps.optimization.services.fuel_calculator import format_optimization_payload
from apps.routing.clients.base import LocationGeocoderProvider, RoutingProvider
from apps.routing.services.location_service import resolve_and_validate_us_location
from apps.routing.services.routing_service import get_driving_route

logger = logging.getLogger(__name__)


def optimize_route_journey(
    origin_input: dict[str, Any],
    destination_input: dict[str, Any],
    corridor_miles: float | None = None,
    routing_provider: RoutingProvider | None = None,
    geocoder_provider: LocationGeocoderProvider | None = None,
) -> dict[str, Any]:
    """
    Orchestrate US location validation, driving route retrieval, spatial fuel station
    discovery, and Dynamic Programming fuel cost optimization.
    """
    t0 = time.perf_counter()

    origin = resolve_and_validate_us_location(
        origin_input, role="origin", geocoder=geocoder_provider
    )
    destination = resolve_and_validate_us_location(
        destination_input, role="destination", geocoder=geocoder_provider
    )

    effective_corridor = (
        float(corridor_miles)
        if corridor_miles is not None
        else float(settings.DEFAULT_CORRIDOR_MILES)
    )
    max_range = float(settings.MAX_VEHICLE_RANGE_MILES)
    mpg = float(settings.VEHICLE_FUEL_EFFICIENCY_MPG)

    route_resp = get_driving_route(
        origin_lat=origin.latitude,
        origin_lon=origin.longitude,
        dest_lat=destination.latitude,
        dest_lon=destination.longitude,
        provider=routing_provider,
    )
    route = route_resp.route

    if route.distance_miles <= 0.05:
        raise NoRouteFoundError(
            detail="Origin and destination resolve to virtually the same point (route distance <= 0.05 miles)."
        )

    candidates = discover_stations_along_route(
        route_coordinates=route.geometry["coordinates"],
        route_distance_miles=route.distance_miles,
        corridor_miles=effective_corridor,
    )

    opt_result = optimize_fuel_stops_dp(
        candidates=candidates,
        total_distance_miles=route.distance_miles,
        max_range_miles=max_range,
        fuel_efficiency_mpg=mpg,
        origin_radius_miles=effective_corridor,
    )

    opt_payload = format_optimization_payload(opt_result, corridor_width_miles=effective_corridor)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    logger.info(
        "Optimized route (%s -> %s): %.2f mi, %d intermediate stops, $%.2f, cached=%s, osrm_calls=%d, %.2f ms",
        origin.state_code,
        destination.state_code,
        route.distance_miles,
        opt_result.intermediate_stops_count,
        opt_payload["fuel_summary"]["total_fuel_cost_usd"],
        route_resp.cached,
        route_resp.routing_api_calls,
        elapsed_ms,
    )

    return {
        "success": True,
        "route": {
            "origin": origin.to_dict(),
            "destination": destination.to_dict(),
            "distance_miles": round(route.distance_miles, 2),
            "duration_minutes": round(route.duration_minutes, 2),
            "geometry": route.geometry,
        },
        "vehicle": opt_payload["vehicle"],
        "fuel_stops": opt_payload["fuel_stops"],
        "fuel_summary": opt_payload["fuel_summary"],
        "optimization": opt_payload["optimization"],
        "map": {
            "provider": "OpenStreetMap",
            "attribution": "© OpenStreetMap contributors",
        },
        "metadata": {
            "routing_provider": route.provider,
            "routing_api_calls": route_resp.routing_api_calls,
            "cached": route_resp.cached,
            "origin_geocode_cached": origin.geocode_cached,
            "destination_geocode_cached": destination.geocode_cached,
            "processing_time_ms": elapsed_ms,
        },
    }
