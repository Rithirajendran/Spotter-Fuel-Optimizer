"""
Benchmark and live verification script for Spotter Fuel Route Optimizer API.

Usage:
    python scripts/benchmark_api.py
"""

import json
import os
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402


def run_benchmark() -> dict:
    client = APIClient()
    cache.clear()

    health_resp = client.get("/api/v1/health/")
    assert health_resp.status_code == 200, health_resp.content

    test_cases = [
        (
            "dallas_to_houston_address",
            {
                "origin": {"address": "Dallas, TX, USA"},
                "destination": {"address": "Houston, TX, USA"},
            },
        ),
        (
            "chicago_to_atlanta_coords",
            {
                "origin": {"latitude": 41.8781, "longitude": -87.6298},
                "destination": {"latitude": 33.7490, "longitude": -84.3880},
            },
        ),
        (
            "dallas_to_chicago_coords",
            {
                "origin": {"latitude": 32.7767, "longitude": -96.7970},
                "destination": {"latitude": 41.8781, "longitude": -87.6298},
            },
        ),
        (
            "miami_to_nyc_coords",
            {
                "origin": {"latitude": 25.7617, "longitude": -80.1918},
                "destination": {"latitude": 40.7128, "longitude": -74.0060},
            },
        ),
    ]

    results = {"health": health_resp.json(), "routes": []}

    for label, payload in test_cases:
        # Uncached request
        t0 = time.perf_counter()
        r1 = client.post("/api/v1/route/optimize/", data=payload, format="json")
        uncached_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        b1 = r1.json()

        # Cached request
        t1 = time.perf_counter()
        r2 = client.post("/api/v1/route/optimize/", data=payload, format="json")
        cached_ms = round((time.perf_counter() - t1) * 1000.0, 2)
        b2 = r2.json()

        entry = {
            "label": label,
            "uncached_status": r1.status_code,
            "uncached_wall_ms": uncached_ms,
            "cached_status": r2.status_code,
            "cached_wall_ms": cached_ms,
        }
        if r1.status_code == 200:
            entry["distance_miles"] = b1["route"]["distance_miles"]
            entry["duration_minutes"] = b1["route"]["duration_minutes"]
            entry["total_gallons"] = b1["fuel_summary"]["total_gallons"]
            entry["total_fuel_cost_usd"] = b1["fuel_summary"]["total_fuel_cost_usd"]
            entry["number_of_stops"] = b1["fuel_summary"]["number_of_stops"]
            entry["uncached_routing_api_calls"] = b1["metadata"]["routing_api_calls"]
            entry["cached_routing_api_calls"] = b2["metadata"]["routing_api_calls"]
            entry["cached_flag_second_call"] = b2["metadata"]["cached"]
            entry["max_segment_miles"] = max(
                s["segment_distance_miles"] for s in b1["fuel_stops"]
            )
            entry["fuel_stops_preview"] = [
                {
                    "stop_order": s["stop_order"],
                    "role": s["role"],
                    "source_station_id": s["source_station_id"],
                    "station_name": s["station_name"],
                    "city": s["city"],
                    "state": s["state"],
                    "retail_price_usd": s["retail_price_usd"],
                    "gallons_purchased": s["gallons_purchased"],
                    "segment_distance_miles": s["segment_distance_miles"],
                    "segment_cost_usd": s["segment_cost_usd"],
                }
                for s in b1["fuel_stops"]
            ]
        else:
            entry["error"] = b1

        results["routes"].append(entry)

    # Error validation checks
    out_of_us = client.post(
        "/api/v1/route/optimize/",
        data={
            "origin": {"latitude": 43.6532, "longitude": -79.3832},  # Toronto, Canada
            "destination": {"latitude": 32.7767, "longitude": -96.7970},
        },
        format="json",
    )
    results["out_of_us_check"] = {
        "status_code": out_of_us.status_code,
        "body": out_of_us.json(),
    }

    report_path = BASE_DIR / "data" / "reports" / "benchmark_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)

    print(json.dumps(results, indent=2))
    return results


if __name__ == "__main__":
    run_benchmark()
