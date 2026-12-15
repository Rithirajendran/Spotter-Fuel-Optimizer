"""Global Dynamic Programming / Shortest-Path fuel stop optimizer."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from apps.common.constants import (
    DEFAULT_CORRIDOR_MILES,
    DEFAULT_FUEL_EFFICIENCY_MPG,
    DEFAULT_MAX_RANGE_MILES,
)
from apps.common.exceptions import InfeasibleFuelRouteError
from apps.fuel_stations.services.spatial import CandidateFuelStation


@dataclass(frozen=True)
class FuelStopDecision:
    """One selected fueling action (starting purchase or intermediate stop) with segment cost."""

    station: CandidateFuelStation
    stop_order: int
    role: str  # "starting_purchase" or "intermediate_stop"
    segment_start_miles: float
    segment_end_miles: float
    segment_distance_miles: float
    gallons_purchased: Decimal
    unit_price_usd: Decimal
    segment_cost_usd: Decimal


@dataclass(frozen=True)
class OptimizationResult:
    """Complete globally optimal fuel plan produced by Dynamic Programming."""

    status: str
    algorithm: str
    total_distance_miles: float
    max_range_miles: float
    fuel_efficiency_mpg: float
    origin_search_radius_miles: float
    starting_fuel_assumption: str
    stops: list[FuelStopDecision]
    total_gallons: Decimal
    total_fuel_cost_usd: Decimal
    intermediate_stops_count: int
    evaluated_candidates_count: int
    eligible_origin_stations_count: int


STARTING_FUEL_ASSUMPTION_TEXT = (
    "Vehicle starts with an empty usable tank and makes an initial fuel purchase at an "
    "eligible origin-area station (within the origin corridor along the route) sufficient "
    "for the first segment, then purchases exact segment fuel at each subsequent stop so "
    "total purchased fuel equals modeled trip consumption and no segment exceeds 500 miles."
)


def optimize_fuel_stops_dp(
    candidates: Sequence[CandidateFuelStation],
    total_distance_miles: float,
    max_range_miles: float = DEFAULT_MAX_RANGE_MILES,
    fuel_efficiency_mpg: float = DEFAULT_FUEL_EFFICIENCY_MPG,
    origin_radius_miles: float = DEFAULT_CORRIDOR_MILES,
) -> OptimizationResult:
    """
    Compute the globally minimum-cost feasible fueling sequence using Dynamic Programming.

    Graph / DP formulation:
    - Nodes: eligible candidate stations sorted by route_progress_miles, plus terminal DESTINATION.
    - Initial states: stations s_0 with 0.0 <= s_0.route_progress_miles <= origin_radius_miles.
    - Segment 0 from s_0 covers [0.0, next_mile] where next_mile <= max_range_miles
      (ensuring both driving distance <= max_range_miles and tank fill <= max_range_miles / mpg).
    - Intermediate transitions s_i -> s_j require s_j.progress > s_i.progress and
      (s_j.progress - s_i.progress) <= max_range_miles.
    - Terminal transition s_i -> DEST requires (total_distance_miles - s_i.progress) <= max_range_miles.
    - Edge cost = (segment_miles / fuel_efficiency_mpg) * s_i.retail_price.
    """
    if total_distance_miles <= 0:
        raise InfeasibleFuelRouteError("Route distance must be greater than zero miles.")

    if not candidates:
        raise InfeasibleFuelRouteError(
            "No geocoded fuel stations were found within the route corridor."
        )

    ordered = sorted(
        candidates,
        key=lambda c: (
            c.route_progress_miles,
            c.retail_price,
            c.estimated_distance_from_route_miles,
            c.source_station_id,
            c.id,
        ),
    )

    mpg_dec = Decimal(str(fuel_efficiency_mpg))
    # Filter to stations within [0, total_distance_miles]
    stations = [c for c in ordered if 0.0 <= c.route_progress_miles <= total_distance_miles + 1e-6]
    if not stations:
        raise InfeasibleFuelRouteError(
            "No geocoded fuel stations lie along the route span."
        )

    eligible_origins = [
        idx for idx, st in enumerate(stations) if st.route_progress_miles <= origin_radius_miles
    ]
    if not eligible_origins:
        nearest_mile = stations[0].route_progress_miles
        raise InfeasibleFuelRouteError(
            f"No reachable origin-area fuel station found within {origin_radius_miles:.1f} miles "
            f"of trip origin (nearest station on route is at {nearest_mile:.1f} miles). "
            "Cannot determine an initial fuel price."
        )

    n = len(stations)
    total_dist_dec = Decimal(str(round(total_distance_miles, 4)))
    max_range_dec = Decimal(str(max_range_miles))
    pos_decs = [Decimal(str(round(st.route_progress_miles, 4))) for st in stations]

    # dp_key[i] = (total_cost_dec, stop_count, sum_detour_miles, path_station_ids_tuple)
    # parent[i] = previous station index or -1 if i is the starting station
    dp_cost: list[Decimal | None] = [None] * n
    dp_tie: list[tuple[int, float, tuple[int, ...]] | None] = [None] * n
    parent: list[int] = [-2] * n  # -2 = unreachable, -1 = starting station

    for idx in eligible_origins:
        dp_cost[idx] = Decimal("0")
        dp_tie[idx] = (1, stations[idx].estimated_distance_from_route_miles, (stations[idx].source_station_id,))
        parent[idx] = -1

    best_dest_cost: Decimal | None = None
    best_dest_tie: tuple[int, float, tuple[int, ...]] | None = None
    best_last_idx: int = -1

    for i in range(n):
        if dp_cost[i] is None or dp_tie[i] is None:
            continue

        st_i = stations[i]
        is_origin_station = parent[i] == -1
        # Starting station covers [0.0, next_pos] so purchased fuel equals total consumption
        effective_start_dec = Decimal("0") if is_origin_station else pos_decs[i]

        # 1. Can station i reach DESTINATION directly?
        dist_to_dest_dec = total_dist_dec - effective_start_dec
        if dist_to_dest_dec <= max_range_dec:
            gallons_to_dest = dist_to_dest_dec / mpg_dec
            seg_cost = gallons_to_dest * st_i.retail_price
            cand_cost = dp_cost[i] + seg_cost
            cand_tie = dp_tie[i]

            if (
                best_dest_cost is None
                or cand_cost < best_dest_cost
                or (cand_cost == best_dest_cost and cand_tie < best_dest_tie)
            ):
                best_dest_cost = cand_cost
                best_dest_tie = cand_tie
                best_last_idx = i

        # 2. Forward transitions to station j > i with strictly greater route progress
        for j in range(i + 1, n):
            st_j = stations[j]
            if pos_decs[j] <= pos_decs[i]:
                continue

            seg_dist_dec = pos_decs[j] - effective_start_dec
            if seg_dist_dec > max_range_dec:
                # Stations are sorted by route_progress_miles, so no further j is reachable
                break

            gallons = seg_dist_dec / mpg_dec
            seg_cost = gallons * st_i.retail_price
            cand_cost = dp_cost[i] + seg_cost
            prev_count, prev_detour, prev_ids = dp_tie[i]
            cand_tie = (
                prev_count + 1,
                round(prev_detour + st_j.estimated_distance_from_route_miles, 6),
                prev_ids + (st_j.source_station_id,),
            )

            if (
                dp_cost[j] is None
                or cand_cost < dp_cost[j]
                or (cand_cost == dp_cost[j] and cand_tie < dp_tie[j])
            ):
                dp_cost[j] = cand_cost
                dp_tie[j] = cand_tie
                parent[j] = i

    if best_last_idx == -1 or best_dest_cost is None:
        raise InfeasibleFuelRouteError(
            f"No feasible sequence of fuel stations exists along the {total_distance_miles:.1f}-mile "
            f"route without exceeding the {max_range_miles:.0f}-mile maximum driving range."
        )

    # Reconstruct selected station chain
    chain_indices: list[int] = []
    curr = best_last_idx
    while curr >= 0:
        chain_indices.append(curr)
        curr = parent[curr]
    chain_indices.reverse()

    # Build exact segment decisions
    decisions: list[FuelStopDecision] = []
    total_gallons = Decimal("0")
    total_cost = Decimal("0")

    for order_idx, st_idx in enumerate(chain_indices):
        st = stations[st_idx]
        seg_start_dec = Decimal("0") if order_idx == 0 else pos_decs[st_idx]
        seg_end_dec = (
            total_dist_dec
            if order_idx == len(chain_indices) - 1
            else pos_decs[chain_indices[order_idx + 1]]
        )
        seg_miles_dec = seg_end_dec - seg_start_dec
        gallons = seg_miles_dec / mpg_dec
        seg_cost = gallons * st.retail_price

        total_gallons += gallons
        total_cost += seg_cost

        decisions.append(
            FuelStopDecision(
                station=st,
                stop_order=order_idx + 1,
                role="starting_purchase" if order_idx == 0 else "intermediate_stop",
                segment_start_miles=round(float(seg_start_dec), 2),
                segment_end_miles=round(float(seg_end_dec), 2),
                segment_distance_miles=round(float(seg_miles_dec), 2),
                gallons_purchased=gallons,
                unit_price_usd=st.retail_price,
                segment_cost_usd=seg_cost,
            )
        )

    return OptimizationResult(
        status="optimal",
        algorithm="dynamic_programming",
        total_distance_miles=round(total_distance_miles, 2),
        max_range_miles=max_range_miles,
        fuel_efficiency_mpg=fuel_efficiency_mpg,
        origin_search_radius_miles=origin_radius_miles,
        starting_fuel_assumption=STARTING_FUEL_ASSUMPTION_TEXT,
        stops=decisions,
        total_gallons=total_gallons,
        total_fuel_cost_usd=total_cost,
        intermediate_stops_count=max(0, len(decisions) - 1),
        evaluated_candidates_count=len(stations),
        eligible_origin_stations_count=len(eligible_origins),
    )
