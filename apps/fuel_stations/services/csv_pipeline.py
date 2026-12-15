"""CSV validation, cleaning, and idempotent database import pipeline."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pandas as pd
from django.conf import settings
from django.db import transaction

from apps.common.constants import (
    CANADIAN_PROVINCE_CODES,
    EXPECTED_CSV_COLUMNS,
    US_STATE_CODES,
)
from apps.fuel_stations.models import FuelStation

logger = logging.getLogger(__name__)


@dataclass
class CleanedStationRecord:
    """Validated US fuel station row ready for persistence."""

    source_station_id: int
    station_name: str
    address: str
    city: str
    state: str
    rack_id: int
    retail_price: Decimal
    record_hash: str


@dataclass
class RejectedRecord:
    """Rejected CSV row with explicit reason."""

    row_number: int
    source_station_id: str
    state: str
    reason: str
    raw_record: dict[str, Any]


@dataclass
class ValidationSummary:
    """Comprehensive audit summary of the CSV validation and cleaning run."""

    source_file: str
    total_rows: int = 0
    columns_valid: bool = False
    columns_found: list[str] = field(default_factory=list)
    missing_columns: list[str] = field(default_factory=list)
    exact_duplicates_removed: int = 0
    canadian_records_filtered: int = 0
    invalid_records_rejected: int = 0
    valid_us_records: int = 0
    unique_us_station_ids: int = 0
    us_states_represented_count: int = 0
    us_states_represented: list[str] = field(default_factory=list)
    us_states_missing: list[str] = field(default_factory=list)
    state_counts: dict[str, int] = field(default_factory=dict)
    canadian_province_counts: dict[str, int] = field(default_factory=dict)
    min_price_usd: float | None = None
    max_price_usd: float | None = None
    missing_values_by_column: dict[str, int] = field(default_factory=dict)
    rejection_breakdown: dict[str, int] = field(default_factory=dict)


def compute_record_hash(
    source_station_id: int,
    station_name: str,
    address: str,
    city: str,
    state: str,
    rack_id: int,
    retail_price: Decimal,
) -> str:
    """Compute deterministic SHA-256 fingerprint for normalized CSV fields."""
    price_str = format(retail_price.normalize(), "f")
    payload = "|".join([
        str(source_station_id),
        station_name,
        address,
        city,
        state,
        str(rack_id),
        price_str,
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_and_clean_csv(
    csv_path: Path | str | None = None,
) -> tuple[ValidationSummary, list[CleanedStationRecord], list[RejectedRecord]]:
    """
    Read, validate, deduplicate, and filter the fuel prices CSV.

    Returns (summary, valid_us_records, rejected_records).
    """
    path = Path(csv_path or settings.SOURCE_CSV_PATH)
    if not path.exists():
        raise FileNotFoundError(f"Fuel prices CSV file not found at: {path}")

    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    summary = ValidationSummary(
        source_file=str(path),
        total_rows=int(len(df)),
        columns_found=list(df.columns),
    )

    missing_cols = [col for col in EXPECTED_CSV_COLUMNS if col not in df.columns]
    summary.missing_columns = missing_cols
    summary.columns_valid = len(missing_cols) == 0

    if not summary.columns_valid:
        raise ValueError(f"CSV is missing required columns: {missing_cols}")

    summary.missing_values_by_column = {
        col: int((df[col].str.strip() == "").sum()) for col in EXPECTED_CSV_COLUMNS
    }

    seen_raw_tuples: set[tuple[str, ...]] = set()
    valid_records: list[CleanedStationRecord] = []
    rejected_records: list[RejectedRecord] = []
    state_counts: dict[str, int] = {}
    canadian_counts: dict[str, int] = {}
    rejection_breakdown: dict[str, int] = {}

    def record_rejection(row_num: int, row_dict: dict[str, str], reason: str) -> None:
        rejection_breakdown[reason] = rejection_breakdown.get(reason, 0) + 1
        rejected_records.append(
            RejectedRecord(
                row_number=row_num,
                source_station_id=row_dict.get("OPIS Truckstop ID", "").strip(),
                state=row_dict.get("State", "").strip().upper(),
                reason=reason,
                raw_record=row_dict,
            )
        )

    for idx, row in enumerate(df.to_dict(orient="records"), start=2):
        normalized_tuple = tuple(str(row[col]).strip() for col in EXPECTED_CSV_COLUMNS)
        if normalized_tuple in seen_raw_tuples:
            summary.exact_duplicates_removed += 1
            record_rejection(idx, row, "exact_duplicate")
            continue
        seen_raw_tuples.add(normalized_tuple)

        raw_id = row["OPIS Truckstop ID"].strip()
        name = row["Truckstop Name"].strip()
        address = row["Address"].strip()
        city = row["City"].strip()
        state = row["State"].strip().upper()
        raw_rack = row["Rack ID"].strip()
        raw_price = row["Retail Price"].strip()

        if state in CANADIAN_PROVINCE_CODES:
            summary.canadian_records_filtered += 1
            canadian_counts[state] = canadian_counts.get(state, 0) + 1
            record_rejection(idx, row, "canadian_record")
            continue

        if state not in US_STATE_CODES:
            summary.invalid_records_rejected += 1
            record_rejection(idx, row, "non_us_or_invalid_state")
            continue

        if not name or not address or not city:
            summary.invalid_records_rejected += 1
            record_rejection(idx, row, "missing_required_text_field")
            continue

        try:
            station_id = int(raw_id)
            if station_id <= 0:
                raise ValueError("station_id must be positive")
        except (ValueError, TypeError):
            summary.invalid_records_rejected += 1
            record_rejection(idx, row, "invalid_station_id")
            continue

        try:
            rack_id = int(raw_rack)
            if rack_id < 0:
                raise ValueError("rack_id must be non-negative")
        except (ValueError, TypeError):
            summary.invalid_records_rejected += 1
            record_rejection(idx, row, "invalid_rack_id")
            continue

        try:
            price = Decimal(raw_price)
            if not price.is_finite() or price <= 0 or math.isnan(float(price)):
                raise ValueError("price must be finite and positive")
        except (InvalidOperation, ValueError, TypeError):
            summary.invalid_records_rejected += 1
            record_rejection(idx, row, "invalid_retail_price")
            continue

        record_hash = compute_record_hash(
            source_station_id=station_id,
            station_name=name,
            address=address,
            city=city,
            state=state,
            rack_id=rack_id,
            retail_price=price,
        )

        valid_records.append(
            CleanedStationRecord(
                source_station_id=station_id,
                station_name=name,
                address=address,
                city=city,
                state=state,
                rack_id=rack_id,
                retail_price=price,
                record_hash=record_hash,
            )
        )
        state_counts[state] = state_counts.get(state, 0) + 1

    represented = sorted(state_counts.keys())
    missing_states = sorted(US_STATE_CODES - set(represented))

    summary.valid_us_records = len(valid_records)
    summary.unique_us_station_ids = len({r.source_station_id for r in valid_records})
    summary.us_states_represented_count = len(represented)
    summary.us_states_represented = represented
    summary.us_states_missing = missing_states
    summary.state_counts = dict(sorted(state_counts.items()))
    summary.canadian_province_counts = dict(sorted(canadian_counts.items()))
    summary.rejection_breakdown = rejection_breakdown

    if valid_records:
        prices = [float(r.retail_price) for r in valid_records]
        summary.min_price_usd = min(prices)
        summary.max_price_usd = max(prices)

    return summary, valid_records, rejected_records


def write_validation_artifacts(
    summary: ValidationSummary,
    valid_records: list[CleanedStationRecord],
    rejected_records: list[RejectedRecord],
    report_filename: str = "validation_report.json",
) -> dict[str, str]:
    """Persist cleaned CSV, rejected CSV, and JSON report to data/."""
    processed_dir = Path(settings.PROCESSED_DATA_DIR)
    reports_dir = Path(settings.REPORTS_DATA_DIR)
    processed_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    cleaned_path = processed_dir / "us_fuel_stations_cleaned.csv"
    rejected_path = processed_dir / "rejected_fuel_records.csv"
    report_path = reports_dir / report_filename

    cleaned_df = pd.DataFrame(
        [
            {
                "source_station_id": r.source_station_id,
                "station_name": r.station_name,
                "address": r.address,
                "city": r.city,
                "state": r.state,
                "rack_id": r.rack_id,
                "retail_price": str(r.retail_price),
                "record_hash": r.record_hash,
            }
            for r in valid_records
        ]
    )
    cleaned_df.to_csv(cleaned_path, index=False)

    rejected_df = pd.DataFrame(
        [
            {
                "row_number": rej.row_number,
                "source_station_id": rej.source_station_id,
                "state": rej.state,
                "reason": rej.reason,
                "raw_record": json.dumps(rej.raw_record),
            }
            for rej in rejected_records
        ]
    )
    rejected_df.to_csv(rejected_path, index=False)

    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(asdict(summary), fh, indent=2)

    return {
        "cleaned_csv": str(cleaned_path),
        "rejected_csv": str(rejected_path),
        "report_json": str(report_path),
    }


@transaction.atomic
def import_fuel_stations_from_csv(csv_path: Path | str | None = None) -> dict[str, Any]:
    """
    Idempotently import cleaned US fuel station records into the database.

    Existing records matched by `record_hash` are preserved without overwriting
    already-persisted geocoding coordinates.
    """
    summary, valid_records, rejected_records = validate_and_clean_csv(csv_path)

    existing_hashes = set(FuelStation.objects.values_list("record_hash", flat=True))
    to_create: list[FuelStation] = []
    skipped_existing = 0

    # Also inherit coordinates if another record for the same OPIS Truckstop ID is already geocoded
    geocoded_by_source_id: dict[int, tuple[float, float, str, str, str]] = {}
    for row in FuelStation.objects.filter(
        latitude__isnull=False, longitude__isnull=False
    ).values(
        "source_station_id",
        "latitude",
        "longitude",
        "geocoding_status",
        "geocoding_quality",
        "matched_address",
    ):
        geocoded_by_source_id[row["source_station_id"]] = (
            row["latitude"],
            row["longitude"],
            row["geocoding_status"],
            row["geocoding_quality"],
            row["matched_address"],
        )

    for rec in valid_records:
        if rec.record_hash in existing_hashes:
            skipped_existing += 1
            continue
        existing_hashes.add(rec.record_hash)

        station = FuelStation(
            source_station_id=rec.source_station_id,
            station_name=rec.station_name,
            address=rec.address,
            city=rec.city,
            state=rec.state,
            rack_id=rec.rack_id,
            retail_price=rec.retail_price,
            record_hash=rec.record_hash,
        )
        if rec.source_station_id in geocoded_by_source_id:
            lat, lon, g_status, g_quality, m_addr = geocoded_by_source_id[rec.source_station_id]
            station.set_coordinates(
                latitude=lat,
                longitude=lon,
                status=g_status,
                quality=g_quality,
                matched_address=m_addr,
            )
        to_create.append(station)

    if to_create:
        FuelStation.objects.bulk_create(to_create, batch_size=500)

    paths = write_validation_artifacts(
        summary,
        valid_records,
        rejected_records,
        report_filename="import_report.json",
    )

    result = {
        "validation": asdict(summary),
        "database": {
            "inserted_count": len(to_create),
            "already_existing_skipped": skipped_existing,
            "total_in_database": FuelStation.objects.count(),
        },
        "artifacts": paths,
    }

    report_path = Path(settings.REPORTS_DATA_DIR) / "import_report.json"
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)

    logger.info(
        "CSV import complete: inserted=%d, skipped=%d, total_db=%d",
        len(to_create),
        skipped_existing,
        result["database"]["total_in_database"],
    )
    return result
