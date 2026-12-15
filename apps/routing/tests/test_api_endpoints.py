"""End-to-end API, Swagger, health, station list, and map template contract tests."""

from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.fuel_stations.models import FuelStation, GeocodingStatus
from apps.routing.clients.base import GeocodedLocation, RouteResult


class APIEndpointsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

        # Seed geocoded stations along Dallas (32.7767, -96.7970) -> Houston (29.7604, -95.3698)
        s1 = FuelStation(
            source_station_id=44,
            station_name="CIRCLE K #2612042",
            address="I-35, EXIT 271",
            city="Dallas",
            state="TX",
            rack_id=595,
            retail_price=Decimal("2.919"),
            record_hash="api_test_h1",
        )
        s1.set_coordinates(32.78, -96.80, GeocodingStatus.MATCHED, "Census_Exact")
        s1.save()

        s2 = FuelStation(
            source_station_id=66803,
            station_name="WOODYS FOOD MART",
            address="I-45 & SR-7, EXIT 164",
            city="Centerville",
            state="TX",
            rack_id=670,
            retail_price=Decimal("2.84566666"),
            record_hash="api_test_h2",
        )
        s2.set_coordinates(31.26, -95.98, GeocodingStatus.MATCHED, "Census_Gazetteer_Place_Fallback")
        s2.save()

    def test_health_station_list_schema_and_map_home(self):
        health = self.client.get("/api/v1/health/")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "healthy")
        self.assertEqual(health.json()["fuel_stations"]["total_records"], 2)

        stations = self.client.get("/api/v1/fuel-stations/?state=TX")
        self.assertEqual(stations.status_code, 200)
        self.assertEqual(stations.json()["count"], 2)

        first_id = stations.json()["results"][0]["id"]
        detail = self.client.get(f"/api/v1/fuel-stations/{first_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["state"], "TX")

        schema = self.client.get("/api/v1/schema/")
        self.assertEqual(schema.status_code, 200)
        docs = self.client.get("/api/v1/docs/")
        self.assertEqual(docs.status_code, 200)

        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        html = home.content.decode("utf-8")
        self.assertIn("leaflet", html.lower())
        self.assertIn("/static/js/map.js", html)
        self.assertIn("map-tile-config", html)
        self.assertIn(
            "server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile",
            html,
        )

    @patch("apps.routing.clients.osrm.OSRMClient.get_route")
    def test_optimize_route_coordinates_and_caching(self, mock_get_route):
        # 240-mile route Dallas -> Centerville -> Houston
        mock_get_route.return_value = (
            RouteResult(
                origin_latitude=32.7767,
                origin_longitude=-96.7970,
                destination_latitude=29.7604,
                destination_longitude=-95.3698,
                distance_meters=386242.56,  # 240.0 miles
                distance_miles=240.0,
                duration_seconds=12600.0,
                duration_minutes=210.0,
                geometry={
                    "type": "LineString",
                    "coordinates": [
                        [-96.7970, 32.7767],
                        [-95.9800, 31.2600],
                        [-95.3698, 29.7604],
                    ],
                },
                provider="osrm",
            ),
            1,
        )

        payload = {
            "origin": {"latitude": 32.7767, "longitude": -96.7970},
            "destination": {"latitude": 29.7604, "longitude": -95.3698},
        }
        r1 = self.client.post("/api/v1/route/optimize/", data=payload, format="json")
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertTrue(b1["success"])
        self.assertEqual(b1["vehicle"]["max_range_miles"], 500.0)
        self.assertEqual(b1["vehicle"]["fuel_efficiency_mpg"], 10.0)
        self.assertEqual(b1["fuel_summary"]["total_distance_miles"], 240.0)
        self.assertEqual(b1["fuel_summary"]["total_gallons"], 24.0)
        # Optimal stops at Centerville ($2.84566666) after ~116 miles from Dallas ($2.919)
        self.assertEqual(b1["fuel_summary"]["number_of_stops"], 1)
        self.assertEqual(b1["optimization"]["algorithm"], "dynamic_programming")
        self.assertEqual(b1["optimization"]["status"], "optimal")
        self.assertEqual(b1["map"]["provider"], "OpenStreetMap")
        self.assertEqual(b1["metadata"]["routing_api_calls"], 1)
        self.assertFalse(b1["metadata"]["cached"])

        # Second call hits route cache -> 0 external calls
        r2 = self.client.post("/api/v1/route/optimize/", data=payload, format="json")
        self.assertEqual(r2.status_code, 200)
        b2 = r2.json()
        self.assertEqual(b2["metadata"]["routing_api_calls"], 0)
        self.assertTrue(b2["metadata"]["cached"])
        self.assertEqual(mock_get_route.call_count, 1)

    @patch("apps.routing.clients.nominatim.NominatimClient.geocode_address")
    @patch("apps.routing.clients.osrm.OSRMClient.get_route")
    def test_optimize_route_address_and_out_of_us_validation(
        self, mock_get_route, mock_geocode
    ):
        mock_geocode.side_effect = [
            GeocodedLocation(32.7767, -96.7970, "Dallas, TX, USA", "nominatim", False),
            GeocodedLocation(29.7604, -95.3698, "Houston, TX, USA", "nominatim", False),
        ]
        mock_get_route.return_value = (
            RouteResult(
                origin_latitude=32.7767,
                origin_longitude=-96.7970,
                destination_latitude=29.7604,
                destination_longitude=-95.3698,
                distance_meters=386242.56,
                distance_miles=240.0,
                duration_seconds=12600.0,
                duration_minutes=210.0,
                geometry={
                    "type": "LineString",
                    "coordinates": [[-96.7970, 32.7767], [-95.3698, 29.7604]],
                },
                provider="osrm",
            ),
            1,
        )

        resp = self.client.post(
            "/api/v1/route/optimize/",
            data={
                "origin": {"address": "Dallas, TX, USA"},
                "destination": {"address": "Houston, TX, USA"},
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["route"]["origin"]["state"], "TX")

        # Out-of-US coordinate rejection
        bad_us = self.client.post(
            "/api/v1/route/optimize/",
            data={
                "origin": {"latitude": 43.6532, "longitude": -79.3832},
                "destination": {"latitude": 32.7767, "longitude": -96.7970},
            },
            format="json",
        )
        self.assertEqual(bad_us.status_code, 400)
        self.assertFalse(bad_us.json()["success"])
        self.assertEqual(bad_us.json()["error"]["code"], "outside_us_bounds")

        # Invalid payload rejection
        bad_input = self.client.post(
            "/api/v1/route/optimize/",
            data={"origin": {"latitude": 32.77}, "destination": {"address": "Houston, TX"}},
            format="json",
        )
        self.assertEqual(bad_input.status_code, 400)
        self.assertFalse(bad_input.json()["success"])
        self.assertEqual(bad_input.json()["error"]["code"], "validation_error")
