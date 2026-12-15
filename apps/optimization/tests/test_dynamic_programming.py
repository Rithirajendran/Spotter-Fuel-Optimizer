"""Independent mathematical tests for the Dynamic Programming fuel optimizer."""

from decimal import Decimal
from django.test import SimpleTestCase

from apps.common.exceptions import InfeasibleFuelRouteError
from apps.fuel_stations.services.spatial import CandidateFuelStation
from apps.optimization.algorithms.dynamic_programming import optimize_fuel_stops_dp
from apps.optimization.services.fuel_calculator import format_optimization_payload


def make_station(
    sid: int,
    progress: float,
    price: str,
    detour: float = 1.0,
    pk: int | None = None,
) -> CandidateFuelStation:
    return CandidateFuelStation(
        id=pk or sid,
        source_station_id=sid,
        station_name=f"Station #{sid}",
        address="I-40",
        city="TestCity",
        state="TX",
        rack_id=100,
        retail_price=Decimal(price),
        latitude=32.0,
        longitude=-96.0,
        geocoding_status="matched",
        geocoding_quality="Census_Exact",
        route_progress_miles=progress,
        estimated_distance_from_route_miles=detour,
    )


class DynamicProgrammingOptimizerTests(SimpleTestCase):
    def test_single_segment_trip_no_intermediate_stops(self):
        # 240-mile trip, origin station at mile 5 ($3.00), another station at mile 150 ($3.50)
        candidates = [
            make_station(1, 5.0, "3.00"),
            make_station(2, 150.0, "3.50"),
        ]
        res = optimize_fuel_stops_dp(candidates, total_distance_miles=240.0)
        self.assertEqual(res.status, "optimal")
        self.assertEqual(res.intermediate_stops_count, 0)
        self.assertEqual(len(res.stops), 1)
        self.assertEqual(res.stops[0].role, "starting_purchase")
        self.assertEqual(res.stops[0].station.source_station_id, 1)
        self.assertEqual(res.total_gallons, Decimal("24.0"))
        self.assertEqual(res.total_fuel_cost_usd, Decimal("72.00"))

    def test_short_trip_stops_early_when_cheaper_station_ahead_saves_money(self):
        # 400-mile trip (within 500-mile range), but S2 at mile 50 is much cheaper ($2.50 vs $4.00)
        # Direct: 40 gal * $4.00 = $160.00
        # Stop at S2: 5 gal * $4.00 + 35 gal * $2.50 = $20 + $87.50 = $107.50
        candidates = [
            make_station(1, 0.0, "4.00"),
            make_station(2, 50.0, "2.50"),
        ]
        res = optimize_fuel_stops_dp(candidates, total_distance_miles=400.0)
        self.assertEqual(res.intermediate_stops_count, 1)
        self.assertEqual([s.station.source_station_id for s in res.stops], [1, 2])
        self.assertEqual(res.total_gallons, Decimal("40.0"))
        self.assertEqual(res.total_fuel_cost_usd, Decimal("107.50"))

    def test_multiple_stops_and_500_mile_constraint(self):
        # 1100-mile trip: optimal chain S1(0, $3.00) -> S2(450, $2.80) -> S3(900, $2.60) -> DEST(1100)
        # Total = 45*3.00 + 45*2.80 + 20*2.60 = 135 + 126 + 52 = $313.00
        candidates = [
            make_station(1, 0.0, "3.00"),
            make_station(2, 450.0, "2.80"),
            make_station(3, 900.0, "2.60"),
        ]
        res = optimize_fuel_stops_dp(candidates, total_distance_miles=1100.0)
        self.assertEqual(res.intermediate_stops_count, 2)
        self.assertEqual(res.total_gallons, Decimal("110.0"))
        self.assertEqual(res.total_fuel_cost_usd, Decimal("313.00"))
        for stop in res.stops:
            self.assertLessEqual(stop.segment_distance_miles, 500.0)

    def test_global_dp_beats_greedy_trap(self):
        # Total distance = 950 miles, range = 500 miles
        # S0 at mile 0: $3.50
        # S1 at mile 400: $3.00
        # S2 at mile 490: $3.30 (greedy "drive farthest before stopping" picks S2!)
        # S3 at mile 600: $2.50
        # Greedy farthest-reachable (S0 -> S2 -> DEST): 49*3.50 + 46*3.30 = 171.50 + 151.80 = $323.30
        # Greedy cheapest-reachable from S0 picks S1 (400), then from S1 picks S3 (600) -> $287.50
        # And compare against greedy "no unnecessary stop if S0 can reach S2":
        # Global DP picks S0 -> S1 -> S3 -> DEST = 40*3.50 + 20*3.00 + 35*2.50 = 140 + 60 + 87.50 = $287.50
        candidates = [
            make_station(1, 0.0, "3.50"),
            make_station(2, 400.0, "3.00"),
            make_station(3, 490.0, "3.30"),
            make_station(4, 600.0, "2.50"),
        ]
        res = optimize_fuel_stops_dp(candidates, total_distance_miles=950.0)
        self.assertEqual([s.station.source_station_id for s in res.stops], [1, 2, 4])
        self.assertEqual(res.total_fuel_cost_usd, Decimal("287.50"))
        self.assertEqual(res.total_gallons, Decimal("95.0"))

    def test_no_origin_station_raises_infeasible(self):
        # Nearest station is at mile 40 (> 25 mile origin radius)
        candidates = [make_station(1, 40.0, "3.00")]
        with self.assertRaises(InfeasibleFuelRouteError):
            optimize_fuel_stops_dp(candidates, total_distance_miles=200.0, origin_radius_miles=25.0)

    def test_gap_exceeding_500_miles_raises_infeasible(self):
        # Gap between mile 10 and mile 520 is 510 miles > 500
        candidates = [
            make_station(1, 10.0, "3.00"),
            make_station(2, 520.0, "3.00"),
        ]
        with self.assertRaises(InfeasibleFuelRouteError):
            optimize_fuel_stops_dp(candidates, total_distance_miles=700.0)

    def test_duplicate_route_positions_and_deterministic_tie_breaking(self):
        # Two stations at exact same route mile 100, and two origin stations with identical price
        candidates = [
            make_station(20, 0.0, "3.00", detour=2.0),
            make_station(10, 0.0, "3.00", detour=0.5),
            make_station(30, 100.0, "2.50", detour=1.0),
            make_station(40, 100.0, "2.50", detour=0.2),
        ]
        res = optimize_fuel_stops_dp(candidates, total_distance_miles=600.0)
        # Origin tie broken by smaller detour (station 10), mile-100 tie broken by smaller detour (station 40)
        self.assertEqual([s.station.source_station_id for s in res.stops], [10, 40])
        payload = format_optimization_payload(res, corridor_width_miles=25.0)
        self.assertEqual(payload["fuel_summary"]["total_fuel_cost_usd"], 155.0)
        self.assertEqual(payload["fuel_summary"]["number_of_stops"], 1)
