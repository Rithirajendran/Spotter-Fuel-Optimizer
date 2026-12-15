"""Tests for route-based spatial station discovery, projection, deduplication, and ordering."""

from decimal import Decimal
from django.test import TestCase

from apps.fuel_stations.models import FuelStation, GeocodingStatus
from apps.fuel_stations.services.spatial import discover_stations_along_route


class SpatialDiscoveryTests(TestCase):
    def setUp(self):
        # Simple east-west corridor along latitude 32.8 from lon -97.0 (Dallas) to -95.0
        # At lat 32.8, 1 deg lon ~ 58.1 miles, so -97.0 -> -95.0 is ~116.2 miles
        s1 = FuelStation(
            source_station_id=1,
            station_name="Start High Price",
            address="A",
            city="Dallas",
            state="TX",
            rack_id=1,
            retail_price=Decimal("3.50"),
            record_hash="h1",
        )
        s1.set_coordinates(32.80, -96.95, GeocodingStatus.MATCHED, "Census_Exact")
        s1.save()

        # Duplicate source_station_id=1 with cheaper quote -> discovery should keep 3.10
        s1_dup = FuelStation(
            source_station_id=1,
            station_name="Start Low Price",
            address="A",
            city="Dallas",
            state="TX",
            rack_id=1,
            retail_price=Decimal("3.10"),
            record_hash="h1b",
        )
        s1_dup.set_coordinates(32.80, -96.95, GeocodingStatus.MATCHED, "Census_Exact")
        s1_dup.save()

        # Mid-route within ~7 miles of route
        s2 = FuelStation(
            source_station_id=2,
            station_name="Mid Route",
            address="B",
            city="Tyler",
            state="TX",
            rack_id=2,
            retail_price=Decimal("2.90"),
            record_hash="h2",
        )
        s2.set_coordinates(32.90, -96.00, GeocodingStatus.MATCHED, "Census_Exact")
        s2.save()

        # Far off-route (~70 miles north of route -> outside 25-mile corridor)
        s3 = FuelStation(
            source_station_id=3,
            station_name="Far Off Route",
            address="C",
            city="Sherman",
            state="TX",
            rack_id=3,
            retail_price=Decimal("2.10"),
            record_hash="h3",
        )
        s3.set_coordinates(33.80, -96.00, GeocodingStatus.MATCHED, "Census_Exact")
        s3.save()

        # Unmatched station (no coordinates)
        FuelStation.objects.create(
            source_station_id=4,
            station_name="Unmatched",
            address="D",
            city="Dallas",
            state="TX",
            rack_id=4,
            retail_price=Decimal("2.00"),
            record_hash="h4",
            geocoding_status=GeocodingStatus.UNMATCHED,
        )

    def test_discovery_filters_corridor_deduplicates_and_orders_by_progress(self):
        route_coords = [[-97.0, 32.8], [-96.0, 32.8], [-95.0, 32.8]]
        candidates = discover_stations_along_route(
            route_coordinates=route_coords,
            route_distance_miles=116.2,
            corridor_miles=25.0,
        )
        self.assertEqual(len(candidates), 2)
        self.assertEqual([c.source_station_id for c in candidates], [1, 2])
        # Deduplication kept cheaper price 3.10 for source_station_id=1
        self.assertEqual(candidates[0].retail_price, Decimal("3.10"))
        # Station 2 is near midpoint (~58 mi) and ~6.9 miles off route
        self.assertAlmostEqual(candidates[1].route_progress_miles, 58.1, delta=1.5)
        self.assertLessEqual(candidates[1].estimated_distance_from_route_miles, 10.0)
        self.assertGreater(candidates[1].route_progress_miles, candidates[0].route_progress_miles)
