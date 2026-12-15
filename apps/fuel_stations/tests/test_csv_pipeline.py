"""Tests for CSV validation, US/Canadian filtering, duplicate removal, and idempotent import."""

import tempfile
from pathlib import Path

from django.test import TestCase

from apps.fuel_stations.models import FuelStation
from apps.fuel_stations.services.csv_pipeline import (
    import_fuel_stations_from_csv,
    validate_and_clean_csv,
)


SAMPLE_CSV = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
100,US STATION A,I-35 EXIT 10,Dallas,TX,10,3.199
100,US STATION A,I-35 EXIT 10,Dallas,TX,10,3.199
101,US STATION B,123 Main St,Houston,tx,11,2.999
102,CANADIAN STATION,HWY 401,Toronto,ON,20,4.500
103,UNKNOWN CODE,100 Center Rd,Nowhere,ZZ,30,3.500
104,BAD PRICE NEG,200 Oak St,Austin,TX,12,-1.50
105,BAD PRICE NAN,300 Elm St,Waco,TX,12,NaN
106,BAD ID,400 Pine St,El Paso,TX,12,3.100
abc,NON INT ID,500 Cedar St,Laredo,TX,12,3.100
"""


class CSVPipelineTests(TestCase):
    def _write_temp_csv(self, content: str) -> Path:
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8")
        tmp.write(content)
        tmp.close()
        return Path(tmp.name)

    def test_missing_columns_raises_value_error(self):
        path = self._write_temp_csv("OPIS Truckstop ID,Truckstop Name\n1,Test\n")
        try:
            with self.assertRaises(ValueError):
                validate_and_clean_csv(path)
        finally:
            path.unlink(missing_ok=True)

    def test_validation_filters_duplicates_canada_invalid_states_and_prices(self):
        path = self._write_temp_csv(SAMPLE_CSV)
        try:
            summary, valid_records, rejected_records = validate_and_clean_csv(path)
            self.assertTrue(summary.columns_valid)
            self.assertEqual(summary.total_rows, 9)
            self.assertEqual(summary.exact_duplicates_removed, 1)
            self.assertEqual(summary.canadian_records_filtered, 1)
            self.assertEqual(summary.invalid_records_rejected, 4)  # ZZ, -1.50, NaN, abc
            # Station 106 had valid int id 106, so valid US records = 100, 101, 106 => 3
            self.assertEqual(summary.valid_us_records, 3)
            self.assertEqual(summary.us_states_represented, ["TX"])
            self.assertEqual(len(rejected_records), 6)
            # Lowercase 'tx' normalized to 'TX'
            self.assertTrue(all(r.state == "TX" for r in valid_records))
        finally:
            path.unlink(missing_ok=True)

    def test_idempotent_import_does_not_duplicate_or_wipe_coords(self):
        path = self._write_temp_csv(SAMPLE_CSV)
        try:
            res1 = import_fuel_stations_from_csv(path)
            self.assertEqual(res1["database"]["inserted_count"], 3)
            self.assertEqual(FuelStation.objects.count(), 3)

            # Simulate geocoding persisted on station 100
            st = FuelStation.objects.get(source_station_id=100)
            st.set_coordinates(32.7767, -96.7970, quality="Census_Exact")
            st.save()

            # Re-run import
            res2 = import_fuel_stations_from_csv(path)
            self.assertEqual(res2["database"]["inserted_count"], 0)
            self.assertEqual(res2["database"]["already_existing_skipped"], 3)
            self.assertEqual(FuelStation.objects.count(), 3)

            st.refresh_from_db()
            self.assertEqual(st.latitude, 32.7767)
            self.assertEqual(st.geocoding_status, "matched")
        finally:
            path.unlink(missing_ok=True)
