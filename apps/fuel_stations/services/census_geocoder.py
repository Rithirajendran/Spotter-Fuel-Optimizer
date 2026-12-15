"""Bulk US Census batch geocoder and recovery pipeline for fuel stations."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import requests
from django.conf import settings
from django.db import transaction

from apps.common.boundaries import get_us_boundary_index
from apps.common.constants import US_STATE_CODES
from apps.fuel_stations.models import FuelStation, GeocodingStatus

logger = logging.getLogger(__name__)

MAX_CENSUS_BATCH_SIZE = 10000

EXIT_CLAUSE_RE = re.compile(
    r",?\s*\bEXIT\s+[A-Z0-9-]+",
    re.IGNORECASE,
)
MM_CLAUSE_RE = re.compile(
    r",?\s*\b(?:MM|MILE\s*MARKER|MILEPOST)\s*[A-Z0-9.]+",
    re.IGNORECASE,
)


@dataclass
class CensusMatchResult:
    """Parsed row from US Census batch geocoder response."""

    unique_id: int
    input_address: str
    match_indicator: str
    match_type: str = ""
    matched_address: str = ""
    longitude: float | None = None
    latitude: float | None = None
    tiger_line_id: str = ""
    side: str = ""
    error: str = ""


@dataclass
class GeocodingSummary:
    """Audit summary for a bulk geocoding run."""

    provider: str
    benchmark: str
    total_unique_stations_targeted: int = 0
    batches_sent: int = 0
    batches_failed: int = 0
    matched_count: int = 0
    matched_exact_count: int = 0
    matched_non_exact_count: int = 0
    recovered_normalized_census_count: int = 0
    recovered_gazetteer_count: int = 0
    recovered_city_fallback_count: int = 0
    tie_count: int = 0
    unmatched_count: int = 0
    failed_count: int = 0
    invalid_boundary_rejected_count: int = 0
    errors: list[str] = field(default_factory=list)


GAZETTEER_SUFFIX_RE = re.compile(
    r"\s+(?:city(?:\s+\(balance\))?|town|village|borough|cdp|municipality|"
    r"unified\s+government(?:\s+\(balance\))?|metropolitan\s+government(?:\s+\(balance\))?|"
    r"consolidated\s+government(?:\s+\(balance\))?|urban\s+county|charter\s+township)$",
    re.IGNORECASE,
)


def _normalize_place_key(city: str) -> str:
    """Normalize a US city/place name for Gazetteer lookup."""
    s = re.sub(r"\s+", " ", city.strip().lower())
    s = s.replace("st. ", "st ").replace("saint ", "st ")
    s = s.replace("mt. ", "mt ").replace("mount ", "mt ")
    s = s.replace("ft. ", "ft ").replace("fort ", "ft ")
    s = re.sub(r"['’]", "", s)
    return s


def load_census_gazetteer_places(
    gazetteer_zip_path: Path | None = None,
) -> dict[tuple[str, str], tuple[float, float, str]]:
    """Load official US Census 2024 National Places Gazetteer (USPS, place_key) -> (lat, lon, name)."""
    path = gazetteer_zip_path or (
        Path(settings.BASE_DIR) / "data" / "boundaries" / "2024_Gaz_place_national.zip"
    )
    if not path.exists():
        raise FileNotFoundError(f"Census Gazetteer file not found at {path}")

    lookup: dict[tuple[str, str], tuple[float, float, str]] = {}
    with zipfile.ZipFile(path, "r") as zf:
        txt_names = [n for n in zf.namelist() if n.endswith(".txt")]
        if not txt_names:
            return lookup
        raw_text = zf.read(txt_names[0]).decode("utf-8", errors="replace")

    lines = [line for line in raw_text.splitlines() if line.strip()]
    for line in lines[1:]:
        cols = [c.strip() for c in line.split("\t")]
        if len(cols) < 12:
            continue
        usps = cols[0].upper()
        full_name = cols[3]
        try:
            lat = float(cols[10])
            lon = float(cols[11])
        except ValueError:
            continue

        stripped = GAZETTEER_SUFFIX_RE.sub("", full_name).strip()
        for variant in {full_name.lower(), stripped.lower(), _normalize_place_key(stripped)}:
            if variant:
                lookup.setdefault((usps, variant), (lat, lon, f"{full_name}, {usps}"))
    return lookup


def normalize_highway_address(address: str) -> str:
    """
    Normalize truckstop highway/exit descriptions for Census intersection retry.

    Example: 'I-44, EXIT 283 & US-69' -> 'I-44 & US-69'
    """
    cleaned = EXIT_CLAUSE_RE.sub("", address or "")
    cleaned = MM_CLAUSE_RE.sub("", cleaned)
    cleaned = re.sub(r"\bSR[-\s]*(\d+)", r"State Route \1", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bCR[-\s]*(\d+)", r"County Road \1", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bHWY\b", "Highway", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*,\s*", ", ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,")
    return cleaned


def build_census_batch_csv(rows: list[tuple[int, str, str, str]]) -> str:
    """
    Format rows as headerless CSV expected by US Census addressbatch endpoint:
    Unique ID, Street Address, City, State, ZIP (blank).
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for uid, address, city, state in rows:
        writer.writerow([str(uid), address.strip(), city.strip(), state.strip().upper(), ""])
    return buffer.getvalue()


def parse_census_batch_response(response_text: str) -> list[CensusMatchResult]:
    """Parse headerless CSV response returned by US Census addressbatch endpoint."""
    results: list[CensusMatchResult] = []
    reader = csv.reader(io.StringIO(response_text))
    for cols in reader:
        if not cols or len(cols) < 3:
            continue
        raw_uid = cols[0].strip()
        try:
            uid = int(raw_uid)
        except ValueError:
            logger.warning("Skipping Census response row with non-integer UID: %r", raw_uid)
            continue

        input_addr = cols[1].strip() if len(cols) > 1 else ""
        indicator = cols[2].strip() if len(cols) > 2 else ""

        if indicator.lower() == "match" and len(cols) >= 6:
            match_type = cols[3].strip()
            matched_addr = cols[4].strip()
            coords_raw = cols[5].strip()
            tiger_id = cols[6].strip() if len(cols) > 6 else ""
            side = cols[7].strip() if len(cols) > 7 else ""

            lon_val: float | None = None
            lat_val: float | None = None
            err = ""
            if "," in coords_raw:
                parts = coords_raw.split(",", 1)
                try:
                    lon_val = float(parts[0].strip())
                    lat_val = float(parts[1].strip())
                except ValueError:
                    err = f"invalid_coordinates:{coords_raw}"
            else:
                err = f"missing_coordinates:{coords_raw}"

            results.append(
                CensusMatchResult(
                    unique_id=uid,
                    input_address=input_addr,
                    match_indicator="Match",
                    match_type=match_type,
                    matched_address=matched_addr,
                    longitude=lon_val,
                    latitude=lat_val,
                    tiger_line_id=tiger_id,
                    side=side,
                    error=err,
                )
            )
        else:
            results.append(
                CensusMatchResult(
                    unique_id=uid,
                    input_address=input_addr,
                    match_indicator=indicator or "No_Match",
                )
            )
    return results


class CensusBatchGeocoder:
    """Client for the official US Census Bureau batch address geocoder."""

    def __init__(
        self,
        endpoint_url: str | None = None,
        benchmark: str | None = None,
        timeout_seconds: float | None = None,
        session: requests.Session | None = None,
    ):
        self.endpoint_url = endpoint_url or settings.CENSUS_GEOCODER_URL
        self.benchmark = benchmark or settings.CENSUS_BENCHMARK
        self.timeout_seconds = timeout_seconds or settings.CENSUS_TIMEOUT_SECONDS
        self.session = session or requests.Session()

    def geocode_batch(
        self,
        rows: list[tuple[int, str, str, str]],
    ) -> list[CensusMatchResult]:
        """Submit up to 10,000 US addresses to Census batch geocoder."""
        if not rows:
            return []
        if len(rows) > MAX_CENSUS_BATCH_SIZE:
            raise ValueError(
                f"Census batch limit is {MAX_CENSUS_BATCH_SIZE} rows; received {len(rows)}."
            )

        csv_payload = build_census_batch_csv(rows)
        files = {
            "addressFile": ("addresses.csv", csv_payload.encode("utf-8"), "text/csv"),
        }
        data = {"benchmark": self.benchmark}

        response = self.session.post(
            self.endpoint_url,
            files=files,
            data=data,
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        return parse_census_batch_response(response.text)


def _persist_station_match(
    source_station_id: int,
    latitude: float,
    longitude: float,
    status: str,
    quality: str,
    matched_address: str,
) -> int:
    """Update all FuelStation rows sharing `source_station_id` with validated coordinates."""
    loc = {
        "type": "Point",
        "coordinates": [round(float(longitude), 7), round(float(latitude), 7)],
    }
    return FuelStation.objects.filter(source_station_id=source_station_id).update(
        latitude=round(float(latitude), 7),
        longitude=round(float(longitude), 7),
        location=loc,
        geocoding_status=status,
        geocoding_quality=quality[:100],
        matched_address=matched_address[:255],
    )


def _mark_station_status(source_station_id: int, status: str, quality: str = "") -> int:
    return FuelStation.objects.filter(source_station_id=source_station_id).update(
        geocoding_status=status,
        geocoding_quality=quality[:100],
    )


def geocode_pending_stations(
    retry_failed: bool = False,
    limit: int | None = None,
    batch_size: int | None = None,
    benchmark: str | None = None,
    recover_normalized: bool = True,
    recover_census_gazetteer: bool = False,
    recover_city_fallback: bool = False,
    gazetteer_only: bool = False,
    nominatim_client: Any = None,
    census_client: CensusBatchGeocoder | None = None,
) -> GeocodingSummary:
    """
    Geocode US FuelStation records in batches via US Census Geocoder.

    Only unique `(source_station_id, address, city, state)` records are sent,
    and results are applied to all rows sharing that `source_station_id`.
    """
    client = census_client or CensusBatchGeocoder(benchmark=benchmark)
    effective_batch_size = min(
        batch_size or settings.CENSUS_BATCH_SIZE,
        MAX_CENSUS_BATCH_SIZE,
    )
    boundary_index = get_us_boundary_index()

    statuses = [GeocodingStatus.PENDING]
    if retry_failed:
        statuses.extend([GeocodingStatus.UNMATCHED, GeocodingStatus.FAILED, GeocodingStatus.TIE])

    qs = (
        FuelStation.objects.filter(
            geocoding_status__in=statuses,
            state__in=US_STATE_CODES,
        )
        .values("source_station_id", "address", "city", "state")
        .order_by("source_station_id")
    )

    unique_targets: dict[int, tuple[int, str, str, str]] = {}
    for row in qs:
        sid = row["source_station_id"]
        if sid not in unique_targets:
            unique_targets[sid] = (sid, row["address"], row["city"], row["state"])
            if limit and len(unique_targets) >= limit:
                break

    targets = list(unique_targets.values())
    summary = GeocodingSummary(
        provider="US Census Bureau Batch Geocoder",
        benchmark=client.benchmark,
        total_unique_stations_targeted=len(targets),
    )

    if not targets:
        return summary

    unmatched_for_recovery: list[tuple[int, str, str, str]] = []

    def process_batches(
        batch_items: list[tuple[int, str, str, str]],
        quality_prefix: str,
        is_normalized_pass: bool = False,
    ) -> list[tuple[int, str, str, str]]:
        remaining_unmatched: list[tuple[int, str, str, str]] = []
        target_lookup = {item[0]: item for item in batch_items}

        for i in range(0, len(batch_items), effective_batch_size):
            chunk = batch_items[i : i + effective_batch_size]
            summary.batches_sent += 1
            try:
                matches = client.geocode_batch(chunk)
            except Exception as exc:
                summary.batches_failed += 1
                err_msg = f"Batch {summary.batches_sent} failed: {exc}"
                summary.errors.append(err_msg)
                logger.error(err_msg)
                for sid, _, _, _ in chunk:
                    _mark_station_status(sid, GeocodingStatus.FAILED, "Batch_Request_Error")
                    summary.failed_count += 1
                continue

            seen_ids: set[int] = set()
            with transaction.atomic():
                for m in matches:
                    seen_ids.add(m.unique_id)
                    if (
                        m.match_indicator == "Match"
                        and m.latitude is not None
                        and m.longitude is not None
                        and not m.error
                    ):
                        if not boundary_index.is_within_us(m.latitude, m.longitude):
                            summary.invalid_boundary_rejected_count += 1
                            _mark_station_status(
                                m.unique_id,
                                GeocodingStatus.FAILED,
                                "Outside_US_Boundary_Rejected",
                            )
                            continue

                        quality = f"{quality_prefix}_{m.match_type or 'Match'}"
                        _persist_station_match(
                            source_station_id=m.unique_id,
                            latitude=m.latitude,
                            longitude=m.longitude,
                            status=GeocodingStatus.MATCHED,
                            quality=quality,
                            matched_address=m.matched_address,
                        )
                        summary.matched_count += 1
                        if is_normalized_pass:
                            summary.recovered_normalized_census_count += 1
                        if (m.match_type or "").lower() == "exact":
                            summary.matched_exact_count += 1
                        else:
                            summary.matched_non_exact_count += 1
                    elif m.match_indicator.lower() == "tie":
                        _mark_station_status(m.unique_id, GeocodingStatus.TIE, "Census_Tie")
                        if m.unique_id in target_lookup:
                            remaining_unmatched.append(target_lookup[m.unique_id])
                    else:
                        _mark_station_status(
                            m.unique_id,
                            GeocodingStatus.UNMATCHED,
                            "Census_No_Match",
                        )
                        if m.unique_id in target_lookup:
                            remaining_unmatched.append(target_lookup[m.unique_id])

                # Handle any rows omitted by Census response
                for sid, addr, city, state in chunk:
                    if sid not in seen_ids:
                        _mark_station_status(sid, GeocodingStatus.FAILED, "Missing_From_Response")
                        remaining_unmatched.append((sid, addr, city, state))

        return remaining_unmatched

    # Pass 1: Original CSV addresses
    if gazetteer_only:
        unmatched_for_recovery = targets
    else:
        unmatched_for_recovery = process_batches(targets, quality_prefix="Census")

    # Pass 2: Normalized highway/intersection retry against US Census
    still_unmatched: list[tuple[int, str, str, str]] = []
    if not gazetteer_only and recover_normalized and unmatched_for_recovery:
        normalized_batch: list[tuple[int, str, str, str]] = []
        for sid, addr, city, state in unmatched_for_recovery:
            norm_addr = normalize_highway_address(addr)
            if norm_addr and norm_addr != addr:
                normalized_batch.append((sid, norm_addr, city, state))
            else:
                still_unmatched.append((sid, addr, city, state))

        if normalized_batch:
            rem = process_batches(
                normalized_batch,
                quality_prefix="Census_Normalized",
                is_normalized_pass=True,
            )
            # Map back original addresses for any still unmatched
            orig_map = {item[0]: item for item in unmatched_for_recovery}
            still_unmatched.extend(orig_map[item[0]] for item in rem if item[0] in orig_map)
    else:
        still_unmatched = unmatched_for_recovery

    # Pass 2b: Official US Census 2024 Places Gazetteer recovery for unmatched highway-exit stations
    if recover_census_gazetteer and still_unmatched:
        try:
            gaz_lookup = load_census_gazetteer_places()
            remaining_after_gaz: list[tuple[int, str, str, str]] = []
            with transaction.atomic():
                for sid, addr, city, state in still_unmatched:
                    st_up = state.strip().upper()
                    c_raw = re.sub(r"\s+", " ", city.strip().lower())
                    c_norm = _normalize_place_key(city)
                    match = gaz_lookup.get((st_up, c_raw)) or gaz_lookup.get((st_up, c_norm))
                    if match is not None:
                        lat, lon, disp = match
                        if boundary_index.is_within_us(lat, lon):
                            _persist_station_match(
                                source_station_id=sid,
                                latitude=lat,
                                longitude=lon,
                                status=GeocodingStatus.MATCHED,
                                quality="Census_Gazetteer_Place_Fallback",
                                matched_address=disp,
                            )
                            summary.recovered_gazetteer_count += 1
                            summary.matched_count += 1
                            continue
                    remaining_after_gaz.append((sid, addr, city, state))
            still_unmatched = remaining_after_gaz
        except FileNotFoundError as exc:
            summary.errors.append(str(exc))
            logger.warning("Census Gazetteer fallback skipped: %s", exc)

    # Pass 3: Optional structured city+state recovery via Nominatim (deduplicated by city+state)
    if recover_city_fallback and still_unmatched:
        if nominatim_client is None:
            from apps.routing.clients.nominatim import NominatimClient
            nominatim_client = NominatimClient()

        city_cache: dict[tuple[str, str], tuple[float, float, str] | None] = {}
        final_unmatched: list[tuple[int, str, str, str]] = []

        for sid, addr, city, state in still_unmatched:
            key = (city.strip().lower(), state.strip().upper())
            if key not in city_cache:
                try:
                    geo = nominatim_client.geocode_us_city_state(city.strip(), state.strip().upper())
                    if geo and boundary_index.is_within_us(geo.latitude, geo.longitude):
                        city_cache[key] = (geo.latitude, geo.longitude, geo.display_name)
                    else:
                        city_cache[key] = None
                except Exception as exc:
                    logger.warning("City fallback geocode failed for %s, %s: %s", city, state, exc)
                    city_cache[key] = None

            cached = city_cache[key]
            if cached is not None:
                lat, lon, disp = cached
                _persist_station_match(
                    source_station_id=sid,
                    latitude=lat,
                    longitude=lon,
                    status=GeocodingStatus.MATCHED,
                    quality="Nominatim_City_Fallback",
                    matched_address=disp,
                )
                summary.recovered_city_fallback_count += 1
                summary.matched_count += 1
            else:
                final_unmatched.append((sid, addr, city, state))

        still_unmatched = final_unmatched

    # Recount final DB statuses among targeted IDs
    targeted_ids = [t[0] for t in targets]
    final_rows = (
        FuelStation.objects.filter(source_station_id__in=targeted_ids)
        .values("source_station_id", "geocoding_status")
        .distinct()
    )
    status_by_sid = {r["source_station_id"]: r["geocoding_status"] for r in final_rows}
    summary.tie_count = sum(1 for s in status_by_sid.values() if s == GeocodingStatus.TIE)
    summary.unmatched_count = sum(
        1 for s in status_by_sid.values() if s == GeocodingStatus.UNMATCHED
    )
    summary.failed_count = sum(1 for s in status_by_sid.values() if s == GeocodingStatus.FAILED)

    reports_dir = Path(settings.REPORTS_DATA_DIR)
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / "geocoding_report.json"
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(asdict(summary), fh, indent=2)

    return summary
