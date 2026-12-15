"""Fuel cost formatting and summary calculation service."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from apps.optimization.algorithms.dynamic_programming import OptimizationResult


def round_usd(amount: Decimal) -> float:
    """Round a Decimal USD amount to two decimal places using standard half-up rounding."""
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def round_gallons(gallons: Decimal) -> float:
    """Round gallons to three decimal places for display."""
    return float(gallons.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def format_optimization_payload(
    result: OptimizationResult,
    corridor_width_miles: float,
) -> dict[str, Any]:
    """Serialize an OptimizationResult into the API fuel_stops, fuel_summary, and optimization blocks."""
    fuel_stops_payload = []
    for decision in result.stops:
        st = decision.station
        fuel_stops_payload.append({
            "stop_order": decision.stop_order,
            "role": decision.role,
            "station_id": st.id,
            "source_station_id": st.source_station_id,
            "station_name": st.station_name,
            "address": st.address,
            "city": st.city,
            "state": st.state,
            "latitude": st.latitude,
            "longitude": st.longitude,
            "retail_price_usd": float(round(st.retail_price, 4)),
            "retail_price_raw_usd": str(st.retail_price),
            "route_progress_miles": round(st.route_progress_miles, 2),
            "estimated_distance_from_route_miles": round(
                st.estimated_distance_from_route_miles, 2
            ),
            "detour_distance_status": "estimated_straight_line",
            "geocoding_quality": st.geocoding_quality,
            "segment_start_miles": decision.segment_start_miles,
            "segment_end_miles": decision.segment_end_miles,
            "segment_distance_miles": decision.segment_distance_miles,
            "gallons_purchased": round_gallons(decision.gallons_purchased),
            "segment_cost_usd": round_usd(decision.segment_cost_usd),
        })

    starting_stop = fuel_stops_payload[0] if fuel_stops_payload else None

    return {
        "vehicle": {
            "max_range_miles": result.max_range_miles,
            "fuel_efficiency_mpg": result.fuel_efficiency_mpg,
        },
        "fuel_stops": fuel_stops_payload,
        "fuel_summary": {
            "total_distance_miles": result.total_distance_miles,
            "total_gallons": round_gallons(result.total_gallons),
            "total_fuel_cost_usd": round_usd(result.total_fuel_cost_usd),
            "number_of_stops": result.intermediate_stops_count,
            "total_fueling_events": len(fuel_stops_payload),
            "starting_purchase": starting_stop,
        },
        "optimization": {
            "algorithm": result.algorithm,
            "status": result.status,
            "starting_fuel_assumption": result.starting_fuel_assumption,
            "corridor_width_miles": corridor_width_miles,
            "candidate_stations_evaluated": result.evaluated_candidates_count,
            "eligible_origin_stations_count": result.eligible_origin_stations_count,
        },
    }
