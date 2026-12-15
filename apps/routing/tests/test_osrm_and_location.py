"""Tests for OSRM client, Nominatim location resolution, caching, and error handling."""

from unittest.mock import MagicMock

import requests
from django.core.cache import cache
from django.test import TestCase

from apps.common.constants import METERS_PER_MILE
from apps.common.exceptions import (
    LocationGeocodingError,
    NoRouteFoundError,
    OutsideUSBoundsError,
    RoutingServiceError,
)
from apps.routing.clients.nominatim import NominatimClient
from apps.routing.clients.osrm import OSRMClient
from apps.routing.services.location_service import resolve_and_validate_us_location
from apps.routing.services.routing_service import get_driving_route


class OSRMAndLocationTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_osrm_success_and_distance_conversion(self):
        mock_session = MagicMock()
        resp = MagicMock()
        resp.status_code = 200
        # 100 miles = 160934.4 meters
        resp.json.return_value = {
            "code": "Ok",
            "routes": [
                {
                    "distance": 160934.4,
                    "duration": 5400.0,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-96.7970, 32.7767], [-95.3698, 29.7604]],
                    },
                }
            ],
        }
        mock_session.get.return_value = resp

        client = OSRMClient(session=mock_session, max_retries=1)
        result, calls = client.get_route(32.7767, -96.7970, 29.7604, -95.3698)
        self.assertEqual(calls, 1)
        self.assertAlmostEqual(result.distance_miles, 160934.4 / METERS_PER_MILE, places=6)
        self.assertAlmostEqual(result.duration_minutes, 90.0, places=6)
        self.assertEqual(result.geometry["type"], "LineString")
        self.assertEqual(len(result.geometry["coordinates"]), 2)

    def test_osrm_error_codes_and_retries(self):
        mock_session = MagicMock()

        # NoRoute -> NoRouteFoundError (no retries)
        r_no_route = MagicMock(status_code=200)
        r_no_route.json.return_value = {"code": "NoRoute", "message": "Impossible route"}
        mock_session.get.return_value = r_no_route
        client = OSRMClient(session=mock_session, max_retries=2)
        with self.assertRaises(NoRouteFoundError):
            client.get_route(32.7, -96.7, 29.7, -95.3)
        self.assertEqual(mock_session.get.call_count, 1)

        # InvalidQuery -> RoutingServiceError
        mock_session.reset_mock()
        r_invalid = MagicMock(status_code=400)
        r_invalid.json.return_value = {"code": "InvalidQuery", "message": "Bad query"}
        mock_session.get.return_value = r_invalid
        with self.assertRaises(RoutingServiceError):
            client.get_route(32.7, -96.7, 29.7, -95.3)

        # Malformed JSON -> RoutingServiceError
        mock_session.reset_mock()
        r_bad_json = MagicMock(status_code=200)
        r_bad_json.json.side_effect = ValueError("Invalid JSON")
        mock_session.get.return_value = r_bad_json
        with self.assertRaises(RoutingServiceError):
            client.get_route(32.7, -96.7, 29.7, -95.3)

        # 503 Service Unavailable -> limited retries (1 + 2 = 3 calls) then RoutingServiceError
        mock_session.reset_mock()
        r_503 = MagicMock(status_code=503)
        mock_session.get.return_value = r_503
        with self.assertRaises(RoutingServiceError):
            client.get_route(32.7, -96.7, 29.7, -95.3)
        self.assertEqual(mock_session.get.call_count, 3)

        # Timeout -> limited retries then RoutingServiceError
        mock_session.reset_mock()
        mock_session.get.side_effect = requests.Timeout("timed out")
        with self.assertRaises(RoutingServiceError):
            client.get_route(32.7, -96.7, 29.7, -95.3)
        self.assertEqual(mock_session.get.call_count, 3)

    def test_route_caching_prevents_second_external_call(self):
        mock_session = MagicMock()
        resp = MagicMock(status_code=200)
        resp.json.return_value = {
            "code": "Ok",
            "routes": [
                {
                    "distance": 384633.216,  # 239 miles
                    "duration": 12600.0,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-96.7970, 32.7767], [-95.3698, 29.7604]],
                    },
                }
            ],
        }
        mock_session.get.return_value = resp
        provider = OSRMClient(session=mock_session)

        r1 = get_driving_route(32.7767, -96.7970, 29.7604, -95.3698, provider=provider)
        self.assertFalse(r1.cached)
        self.assertEqual(r1.routing_api_calls, 1)

        r2 = get_driving_route(32.7767, -96.7970, 29.7604, -95.3698, provider=provider)
        self.assertTrue(r2.cached)
        self.assertEqual(r2.routing_api_calls, 0)
        self.assertEqual(mock_session.get.call_count, 1)

    def test_location_validation_address_coords_and_us_bounds(self):
        # Coordinate inside US
        loc = resolve_and_validate_us_location({"latitude": 32.7767, "longitude": -96.7970})
        self.assertEqual(loc.state_code, "TX")

        # Coordinate outside US (Toronto)
        with self.assertRaises(OutsideUSBoundsError):
            resolve_and_validate_us_location({"latitude": 43.6532, "longitude": -79.3832})

        # Out-of-range coordinate
        with self.assertRaises(LocationGeocodingError):
            resolve_and_validate_us_location({"latitude": 95.0, "longitude": -96.0})

        # Mocked Nominatim address geocoder with caching
        mock_session = MagicMock()
        resp = MagicMock(status_code=200)
        resp.json.return_value = [
            {"lat": "32.7767", "lon": "-96.7970", "display_name": "Dallas, TX, USA"}
        ]
        mock_session.get.return_value = resp
        nom = NominatimClient(session=mock_session, rate_limit_seconds=0.0)

        loc1 = resolve_and_validate_us_location({"address": "Dallas, TX, USA"}, geocoder=nom)
        self.assertEqual(loc1.state_code, "TX")
        self.assertFalse(loc1.geocode_cached)

        loc2 = resolve_and_validate_us_location({"address": "  dallas,  tx, usa "}, geocoder=nom)
        self.assertTrue(loc2.geocode_cached)
        self.assertEqual(mock_session.get.call_count, 1)
