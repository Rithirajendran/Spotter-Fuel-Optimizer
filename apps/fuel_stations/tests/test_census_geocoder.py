"""Tests for US Census batch geocoding request/response parsing and failure handling."""

from decimal import Decimal
from unittest.mock import MagicMock

import requests
from django.test import TestCase

from apps.fuel_stations.models import FuelStation, GeocodingStatus
from apps.fuel_stations.services.census_geocoder import (
    CensusBatchGeocoder,
    build_census_batch_csv,
    geocode_pending_stations,
    normalize_highway_address,
    parse_census_batch_response,
)


class CensusGeocoderTests(TestCase):
    def setUp(self):
        FuelStation.objects.create(
            source_station_id=10,
            station_name="Station Ten",
            address="4600 Silver Hill Rd",
            city="Washington",
            state="DC",
            rack_id=1,
            retail_price=Decimal("3.299"),
            record_hash="hash_10",
        )
        FuelStation.objects.create(
            source_station_id=20,
            station_name="Station Twenty",
            address="I-44, EXIT 283 & US-69",
            city="Big Cabin",
            state="OK",
            rack_id=2,
            retail_price=Decimal("3.007"),
            record_hash="hash_20",
        )
        FuelStation.objects.create(
            source_station_id=30,
            station_name="Station Thirty (Foreign Bad Match)",
            address="100 Test Rd",
            city="Dallas",
            state="TX",
            rack_id=3,
            retail_price=Decimal("2.999"),
            record_hash="hash_30",
        )

    def test_build_batch_csv_format_and_normalization(self):
        payload = build_census_batch_csv([(10, "4600 Silver Hill Rd", "Washington", "dc")])
        self.assertEqual(payload.strip(), "10,4600 Silver Hill Rd,Washington,DC,")
        self.assertEqual(normalize_highway_address("I-44, EXIT 283 & US-69"), "I-44 & US-69")

    def test_parse_census_response_lon_lat_order_and_statuses(self):
        raw = (
            '"10","4600 Silver Hill Rd, Washington, DC, ","Match","Exact",'
            '"4600 SILVER HILL RD, WASHINGTON, DC, 20233","-76.92744,38.845985","76355984","L"\n'
            '"20","I-44, EXIT 283 & US-69, Big Cabin, OK, ","No_Match"\n'
            '"30","100 Test Rd, Dallas, TX, ","Tie"\n'
        )
        parsed = parse_census_batch_response(raw)
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0].match_indicator, "Match")
        self.assertEqual(parsed[0].match_type, "Exact")
        self.assertAlmostEqual(parsed[0].longitude, -76.92744)
        self.assertAlmostEqual(parsed[0].latitude, 38.845985)
        self.assertEqual(parsed[1].match_indicator, "No_Match")
        self.assertEqual(parsed[2].match_indicator, "Tie")

    def test_mocked_batch_geocoding_persists_valid_and_rejects_outside_us(self):
        mock_session = MagicMock()
        # Pass 1 response: station 10 matches DC, station 20 No_Match, station 30 matches Toronto coords (outside US!)
        resp1 = MagicMock()
        resp1.status_code = 200
        resp1.text = (
            '"10","4600 Silver Hill Rd, Washington, DC, ","Match","Exact",'
            '"4600 SILVER HILL RD, WASHINGTON, DC, 20233","-76.92744,38.845985","1","L"\n'
            '"20","I-44, EXIT 283 & US-69, Big Cabin, OK, ","No_Match"\n'
            '"30","100 Test Rd, Dallas, TX, ","Match","Non_Exact",'
            '"100 TEST RD, TORONTO, ON","-79.3832,43.6532","2","R"\n'
        )
        # Pass 2 normalized retry for station 20 -> No_Match
        resp2 = MagicMock()
        resp2.status_code = 200
        resp2.text = '"20","I-44 & US-69, Big Cabin, OK, ","No_Match"\n'
        mock_session.post.side_effect = [resp1, resp2]

        client = CensusBatchGeocoder(session=mock_session)
        summary = geocode_pending_stations(census_client=client, recover_normalized=True)

        self.assertEqual(summary.matched_count, 1)
        self.assertEqual(summary.invalid_boundary_rejected_count, 1)
        self.assertEqual(summary.unmatched_count, 1)

        s10 = FuelStation.objects.get(source_station_id=10)
        self.assertEqual(s10.geocoding_status, GeocodingStatus.MATCHED)
        self.assertAlmostEqual(s10.latitude, 38.845985, places=5)
        self.assertAlmostEqual(s10.longitude, -76.92744, places=5)

        s30 = FuelStation.objects.get(source_station_id=30)
        self.assertEqual(s30.geocoding_status, GeocodingStatus.FAILED)
        self.assertIsNone(s30.latitude)

    def test_batch_network_failure_marks_failed_gracefully(self):
        mock_session = MagicMock()
        mock_session.post.side_effect = requests.Timeout("Census API timeout")
        client = CensusBatchGeocoder(session=mock_session)
        summary = geocode_pending_stations(census_client=client, recover_normalized=False)
        self.assertEqual(summary.batches_failed, 1)
        self.assertEqual(summary.failed_count, 3)
        self.assertTrue(all(
            s.geocoding_status == GeocodingStatus.FAILED for s in FuelStation.objects.all()
        ))
