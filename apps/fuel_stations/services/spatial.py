"""Route-corridor spatial discovery and station projection services."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from django.conf import settings
from django.db import connection
from django.db.models import Q
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from apps.common.constants import METERS_PER_MILE
from apps.fuel_stations.models import FuelStation, GeocodingStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CandidateFuelStation:
    """A geocoded US fuel station projected onto a driving route."""

    id: int
    source_station_id: int
    station_name: str
    address: str
    city: str
    state: str
    rack_id: int
    retail_price: Decimal
    latitude: float
    longitude: float
    geocoding_status: str
    geocoding_quality: str
    route_progress_miles: float
    estimated_distance_from_route_miles: float


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Fast great-circle distance in statute miles for route vertex accumulation."""
    r_miles = 3958.7613
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * r_miles * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _postgis_available() -> bool:
    """Return True if PostgreSQL + PostGIS extension is active."""
    if connection.vendor != "postgresql":
        return False
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'postgis'")
            return cursor.fetchone() is not None
    except Exception:
        return False


def _query_stations_postgis(
    route_coords: Sequence[tuple[float, float]],
    corridor_miles: float,
) -> list[FuelStation]:
    """Use PostGIS ST_DWithin on geography(Point, 4326) when PostGIS is available."""
    # Downsample very dense geometries slightly for the SQL geography filter only;
    # exact projection still uses full geometry.
    step = max(1, len(route_coords) // 400)
    sampled = list(route_coords[::step])
    if sampled[-1] != route_coords[-1]:
        sampled.append(route_coords[-1])

    wkt_coords = ", ".join(f"{lon} {lat}" for lon, lat in sampled)
    linestring_wkt = f"LINESTRING({wkt_coords})"
    # Pad slightly (+2 miles) to account for downsampling before exact Shapely check
    radius_meters = (corridor_miles + 2.0) * METERS_PER_MILE

    sql = """
        SELECT id, source_station_id, station_name, address, city, state,
               rack_id, retail_price, latitude, longitude,
               geocoding_status, geocoding_quality
        FROM fuel_stations
        WHERE geocoding_status = %s
          AND latitude IS NOT NULL
          AND longitude IS NOT NULL
          AND retail_price > 0
          AND ST_DWithin(
              ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography,
              ST_GeogFromText(%s),
              %s
          )
        ORDER BY source_station_id, retail_price, id
    """
    return list(
        FuelStation.objects.raw(
            sql,
            [GeocodingStatus.MATCHED, f"SRID=4326;{linestring_wkt}", radius_meters],
        )
    )


def _query_stations_bbox_chunks(
    route_coords: Sequence[tuple[float, float]],
    corridor_miles: float,
) -> list[FuelStation]:
    """
    Query DB stations using indexed bounding-box chunks along the route.

    Chunking avoids loading unrelated stations across the entire country on long
    diagonal routes while still utilizing the B-tree index on (geocoding_status, latitude, longitude).
    """
    # Build up to ~12 bounding boxes along the route
    n = len(route_coords)
    chunk_size = max(1, math.ceil(n / 12))
    q_filter = Q()

    for start_idx in range(0, n, chunk_size):
        end_idx = min(n, start_idx + chunk_size + 1)
        chunk = route_coords[start_idx:end_idx]
        lats = [pt[1] for pt in chunk]
        lons = [pt[0] for pt in chunk]
        min_lat, max_lat = min(lats), max(lats)
        min_lon, max_lon = min(lons), max(lons)

        max_abs_lat = max(abs(min_lat), abs(max_lat))
        lat_pad = (corridor_miles + 1.0) / 68.7
        cos_lat = max(math.cos(math.radians(max_abs_lat)), 0.2)
        lon_pad = (corridor_miles + 1.0) / (69.172 * cos_lat)

        q_filter |= Q(
            latitude__gte=min_lat - lat_pad,
            latitude__lte=max_lat + lat_pad,
            longitude__gte=min_lon - lon_pad,
            longitude__lte=max_lon + lon_pad,
        )

    return list(
        FuelStation.objects.filter(
            geocoding_status=GeocodingStatus.MATCHED,
            latitude__isnull=False,
            longitude__isnull=False,
            retail_price__gt=0,
        )
        .filter(q_filter)
        .only(
            "id",
            "source_station_id",
            "station_name",
            "address",
            "city",
            "state",
            "rack_id",
            "retail_price",
            "latitude",
            "longitude",
            "geocoding_status",
            "geocoding_quality",
        )
        .order_by("source_station_id", "retail_price", "id")
    )


def discover_stations_along_route(
    route_coordinates: Sequence[Sequence[float]],
    route_distance_miles: float,
    corridor_miles: float | None = None,
) -> list[CandidateFuelStation]:
    """
    Find, project, deduplicate, and sort geocoded fuel stations within `corridor_miles`
    of the actual driving route LineString (`[[lon, lat], ...]`).
    """
    if len(route_coordinates) < 2:
        return []

    corridor = (
        float(corridor_miles)
        if corridor_miles is not None
        else float(settings.DEFAULT_CORRIDOR_MILES)
    )
    coords: list[tuple[float, float]] = [(float(pt[0]), float(pt[1])) for pt in route_coordinates]

    # 1. Precompute cumulative geodesic miles along route vertices, scaled to OSRM total distance
    raw_cum_miles = [0.0]
    for i in range(1, len(coords)):
        lon1, lat1 = coords[i - 1]
        lon2, lat2 = coords[i]
        raw_cum_miles.append(raw_cum_miles[-1] + _haversine_miles(lat1, lon1, lat2, lon2))

    raw_total = raw_cum_miles[-1]
    scale = (route_distance_miles / raw_total) if raw_total > 0 else 1.0
    cum_miles = [m * scale for m in raw_cum_miles]

    # 2. Fetch candidate stations via spatial DB query (PostGIS or indexed bounding-box chunks)
    if _postgis_available():
        db_candidates = _query_stations_postgis(coords, corridor)
    else:
        db_candidates = _query_stations_bbox_chunks(coords, corridor)

    if not db_candidates:
        return []

    # 3. Build STRtree over route segments for fast local segment lookup
    segments = [LineString([coords[i], coords[i + 1]]) for i in range(len(coords) - 1)]
    seg_tree = STRtree(segments)
    # Conservative degree search radius (at 49 deg N, 1 deg lon ~ 45 mi; 1 deg lat ~ 69 mi)
    deg_radius = (corridor + 2.0) / 40.0

    # Deduplicate by physical source_station_id (keeping cheapest valid quote at that station)
    best_by_station_id: dict[int, CandidateFuelStation] = {}

    for st in db_candidates:
        if st.latitude is None or st.longitude is None or st.retail_price <= 0:
            continue

        pt = Point(st.longitude, st.latitude)
        nearby_seg_indices = seg_tree.query(pt.buffer(deg_radius))
        if len(nearby_seg_indices) == 0:
            continue

        best_dist_miles = float("inf")
        best_progress_miles = 0.0

        for seg_idx in nearby_seg_indices:
            lon1, lat1 = coords[seg_idx]
            lon2, lat2 = coords[seg_idx + 1]
            mid_lat = 0.5 * (lat1 + lat2)
            cos_lat = max(math.cos(math.radians(mid_lat)), 0.1)

            # Local tangent-plane projection onto segment [A, B]
            dx = (lon2 - lon1) * cos_lat
            dy = lat2 - lat1
            seg_len_sq = dx * dx + dy * dy
            if seg_len_sq <= 1e-18:
                t = 0.0
            else:
                px = (st.longitude - lon1) * cos_lat
                py = st.latitude - lat1
                t = max(0.0, min(1.0, (px * dx + py * dy) / seg_len_sq))

            proj_lon = lon1 + t * (lon2 - lon1)
            proj_lat = lat1 + t * (lat2 - lat1)

            dist_miles = _haversine_miles(st.latitude, st.longitude, proj_lat, proj_lon)
            if dist_miles < best_dist_miles:
                best_dist_miles = dist_miles
                seg_miles = cum_miles[seg_idx + 1] - cum_miles[seg_idx]
                best_progress_miles = cum_miles[seg_idx] + t * seg_miles

        if best_dist_miles <= corridor:
            candidate = CandidateFuelStation(
                id=st.id,
                source_station_id=st.source_station_id,
                station_name=st.station_name,
                address=st.address,
                city=st.city,
                state=st.state,
                rack_id=st.rack_id,
                retail_price=Decimal(st.retail_price),
                latitude=st.latitude,
                longitude=st.longitude,
                geocoding_status=st.geocoding_status,
                geocoding_quality=st.geocoding_quality,
                route_progress_miles=round(best_progress_miles, 4),
                estimated_distance_from_route_miles=round(best_dist_miles, 4),
            )
            existing = best_by_station_id.get(st.source_station_id)
            if existing is None or (
                candidate.retail_price,
                candidate.id,
            ) < (existing.retail_price, existing.id):
                best_by_station_id[st.source_station_id] = candidate

    candidates = list(best_by_station_id.values())
    candidates.sort(
        key=lambda c: (c.route_progress_miles, c.retail_price, c.source_station_id, c.id)
    )
    return candidates
