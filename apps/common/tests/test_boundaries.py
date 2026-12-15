"""Tests for US geographic boundary validation (polygon-based, not bounding-box)."""

from django.test import SimpleTestCase
from apps.common.boundaries import get_us_boundary_index


class USBoundaryIndexTests(SimpleTestCase):
    def test_us_cities_inside_boundaries(self):
        idx = get_us_boundary_index()
        self.assertEqual(idx.find_state(32.7767, -96.7970), "TX")  # Dallas, TX
        self.assertEqual(idx.find_state(29.7604, -95.3698), "TX")  # Houston, TX
        self.assertEqual(idx.find_state(42.3314, -83.0458), "MI")  # Detroit, MI
        self.assertEqual(idx.find_state(31.7619, -106.4850), "TX")  # El Paso, TX
        self.assertEqual(idx.find_state(40.7128, -74.0060), "NY")  # NYC, NY
        self.assertTrue(idx.is_within_us(25.7617, -80.1918))  # Miami, FL

    def test_canadian_mexican_and_ocean_locations_rejected(self):
        idx = get_us_boundary_index()
        # Canadian cities including border cities right across rivers from US cities
        self.assertFalse(idx.is_within_us(43.6532, -79.3832))  # Toronto, ON
        self.assertFalse(idx.is_within_us(49.2827, -123.1207))  # Vancouver, BC
        self.assertFalse(idx.is_within_us(42.3149, -83.0364))  # Windsor, ON
        self.assertFalse(idx.is_within_us(42.9018, -78.9322))  # Fort Erie, ON
        # Mexican border cities
        self.assertFalse(idx.is_within_us(32.5149, -117.0382))  # Tijuana, MX
        self.assertFalse(idx.is_within_us(31.6904, -106.4245))  # Juarez, MX
        # Atlantic Ocean
        self.assertFalse(idx.is_within_us(35.0, -70.0))
