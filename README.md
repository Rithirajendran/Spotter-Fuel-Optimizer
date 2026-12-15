# Spotter Fuel Route Optimizer

A Django REST API and interactive Leaflet.js map application built for the **Spotter Backend Django Engineer Assessment**. Given a start and destination anywhere within the United States (by human-readable address or geographic coordinates), the service computes a real driving route, discovers fuel stations along the corridor from the supplied OPIS fuel price dataset, and uses Dynamic Programming to find the globally minimum-cost sequence of fuel purchases obeying a **500-mile maximum driving range** and **10 MPG fuel efficiency**.

---

## Key Features

- **Flexible Location Input & Polygon US Boundary Validation**: Accepts either `{ "address": "..." }` or `{ "latitude": ..., "longitude": ... }`. Validates US membership against official U.S. Census 5m state/DC GeoJSON polygons via Shapely `STRtree` (accurately rejecting Canadian cities like Toronto/Windsor and Mexican cities like Tijuana/Juárez, unlike coarse bounding boxes).
- **Single-Call External Routing (`OSRM`)**: Fetches full GeoJSON `LineString` geometry, distance (`1 mile = 1609.344 m`), and duration with **1 OSRM call per uncached route** and **0 calls on cache hits** (never calls OSRM per fuel station).
- **Idempotent CSV Pipeline & Two-Stage Bulk Geocoding**:
  - Validates, deduplicates (`26` exact duplicates removed), filters Canadian provinces (`620` rows), and imports `7,505` unique US records across `48` states from `fuel-prices-for-be-assessment.csv`.
  - Bulk-geocodes US addresses offline via the official **U.S. Census Batch Geocoder** (`addressbatch`) and recovers highway-exit addresses (`I-45, EXIT 271`) via the **2024 U.S. Census National Places Gazetteer**, reaching **`7,102 / 7,505` (`94.63%`)** geocoded stations with zero runtime station geocoding during API requests.
- **Globally Optimal Fuel Stop Selection (Dynamic Programming)**: Uses exact `Decimal` route positions over a monotonic route DAG to minimize total USD expenditure under `MAX_RANGE_MILES = 500` and `FUEL_EFFICIENCY_MPG = 10` (avoiding greedy local traps).
- **Empty-Tank Start Consistency**: Explicitly models and prices the starting fuel purchase at an eligible origin-area station so `total_gallons == total_distance_miles / 10`.
- **Interactive Leaflet + OpenStreetMap Dashboard (`/`)**: Renders the route polyline, origin/destination markers, starting vs. intermediate fuel stop markers, station price/segment popups, and cost summary cards.
- **OpenAPI 3 / Swagger (`/api/v1/docs/`) & Postman Collection**: Versioned `/api/v1/` endpoints, consistent error envelopes (`400`, `422`, `502`, `503`), pagination, and filtering.

---

## Architecture

```mermaid
flowchart LR
    U["User / Postman / Leaflet UI"] --> API["DRF Views (/api/v1/)"]
    API --> LOC["LocationService + Nominatim (cached)"]
    LOC --> POLY["USBoundaryIndex (Shapely 51 State Polygons)"]
    POLY --> ROUTE["RoutingService (1 OSRM call uncached, 0 cached)"]
    ROUTE --> SPATIAL["Corridor Discovery (DB BBox + 25-mi Projection)"]
    SPATIAL --> DP["Dynamic Programming Optimizer (<= 500 mi, 10 MPG)"]
    DP --> CALC["FuelCalculator (Decimal USD & Gallons)"]
    CALC --> RESP["JSON Response / Leaflet Map"]
```

Detailed documentation:
- [Architecture Overview](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/docs/ARCHITECTURE.md)
- [Optimization Algorithm & Math](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/docs/ALGORITHM.md)
- [Assumptions, Dataset Limitations & Attribution](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/docs/ASSUMPTIONS.md)
- [Automated Test & Benchmark Report](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/docs/TEST_REPORT.md)
- [5-Minute Loom Script](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/docs/LOOM_SCRIPT.md)
- [Final Acceptance Status](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/docs/FINAL_STATUS.md)

---

## Technology Stack

- **Backend**: Python 3.11, Django `5.2.20`, Django REST Framework `3.16.1`, `drf-spectacular` `0.29.0`
- **Data & Geospatial**: `pandas` `3.0.6`, `shapely` `2.1.2`, `geopy` `2.4.1`
- **Databases & Cache**: PostgreSQL + PostGIS (production / Docker Compose) with SQLite local fallback (`DB_ENGINE=sqlite`); Redis optional (`CACHE_BACKEND=redis`) with `LocMemCache` fallback
- **External Services (Free)**: OSRM public driving API (`router.project-osrm.org`), U.S. Census Batch Geocoder & Places Gazetteer, OpenStreetMap Nominatim (forward address lookup only, rate-limited & cached)
- **Frontend**: Vanilla JavaScript + HTML/CSS + Leaflet.js + OpenStreetMap tiles

---

## Dataset Summary & Limitations

Source file: `fuel-prices-for-be-assessment.csv`

| Metric | Observed Value |
| --- | --- |
| Total raw CSV rows | `8,151` (`7` columns, `0` missing values) |
| Exact duplicate rows removed | `26` (all in `IL`) |
| Canadian rows filtered | `620` across 9 provinces (`AB:180, BC:121, MB:42, NB:4, NS:6, ON:217, QC:6, SK:36, YT:8`) |
| Retained unique US rows | `7,505` (`6,626` unique `OPIS Truckstop ID`s) |
| US states covered | `48` states (`AK`, `DC`, `HI` not present in CSV) |
| Retail price range | `$2.687333` – `$6.399` per gallon |
| Geocoded US DB records | `7,102 / 7,505` (`94.63%`) via Census Batch (`867`) + Census Gazetteer (`6,235`) |

See [docs/ASSUMPTIONS.md](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/docs/ASSUMPTIONS.md) for full caveats on highway-exit addresses, estimated straight-line detour distance, and regional sparsity (e.g., California only contains 16 rows).

---

## Installation & Setup (macOS `zsh`)

### 1. Prerequisites
- Python `3.11+` (`brew install python@3.11`)
- Optional for spatial DB: PostgreSQL + PostGIS (`brew install postgresql postgis gdal`) or Docker Desktop

### 2. Clone & Activate Virtual Environment (`zsh`)

```zsh
git clone <your-repo-url>
cd Spotter-Fuel-Optimizer
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure `.env`

```zsh
cp .env.example .env
```

Default `.env` uses `DB_ENGINE=sqlite` and `CACHE_BACKEND=locmem` for instant local startup. To use PostgreSQL/PostGIS and Redis instead, set:

```dotenv
DB_ENGINE=postgis
DB_NAME=spotter_fuel
DB_USER=postgres
DB_PASSWORD=postgres
DB_HOST=localhost
DB_PORT=5432
CACHE_BACKEND=redis
REDIS_URL=redis://localhost:6379/1
```

Or run PostgreSQL/PostGIS + Redis + Django via Docker Compose:

```zsh
docker compose up --build
```

### 4. Run Migrations, Validate & Import CSV

Ensure `fuel-prices-for-be-assessment.csv` is in the project root, then run:

```zsh
python manage.py migrate
python manage.py validate_fuel_data
python manage.py import_fuel_stations
```

### 5. Bulk Geocode US Fuel Stations

Run the US Census batch geocoder (skipping already-matched rows cleanly) and recover highway-exit addresses via the bundled 2024 U.S. Census National Places Gazetteer:

```zsh
python manage.py geocode_fuel_stations --batch-size 500
python manage.py geocode_fuel_stations --recover-census-gazetteer
```

### 6. Start Server & Open Interfaces

```zsh
python manage.py runserver
```

- **Interactive Map**: `http://127.0.0.1:8000/`
- **Swagger UI**: `http://127.0.0.1:8000/api/v1/docs/`
- **OpenAPI Schema**: `http://127.0.0.1:8000/api/v1/schema/`
- **Health Check**: `http://127.0.0.1:8000/api/v1/health/`

---

## REST API Reference & Verified Examples

### Endpoints

- `GET /api/v1/health/` — System, DB, station count, and cache health check
- `POST /api/v1/route/optimize/` — Compute route + cost-optimal fuel stops
- `GET /api/v1/fuel-stations/` — Paginated station catalog (filters: `state`, `city`, `geocoding_status`, `source_station_id`, `search`)
- `GET /api/v1/fuel-stations/{id}/` — Single station detail
- `GET /api/v1/schema/` & `GET /api/v1/docs/` — OpenAPI schema and Swagger UI

### Example Request (`POST /api/v1/route/optimize/`)

**Address Mode**:
```json
{
  "origin": { "address": "Dallas, TX, USA" },
  "destination": { "address": "Houston, TX, USA" }
}
```

**Coordinate Mode**:
```json
{
  "origin": { "latitude": 32.7767, "longitude": -96.7970 },
  "destination": { "latitude": 41.8781, "longitude": -87.6298 }
}
```

**Observed Output Summary (Dallas, TX -> Houston, TX)**:
- `route.distance_miles`: `238.48`, `route.duration_minutes`: `253.38`
- `fuel_summary`: `total_gallons: 23.848`, `total_fuel_cost_usd: 65.72`, `number_of_stops: 0`, `total_fueling_events: 1`
- Starting purchase: `One9 #1248` (`OPIS ID 63669`, Wilmer, TX) at `$2.7557/gal`
- Uncached `routing_api_calls`: `1` (`3,153.58 ms`); Cached second request `routing_api_calls`: `0` (`111.69 ms`, `cached: true`)

**Observed Multi-Stop Output (Miami, FL -> New York, NY)**:
- `1,278.58` miles, `127.858` gallons, `$383.13` total USD, `10` intermediate stops (`11` total fueling events), `max_segment_miles = 497.64 <= 500`.

**Using Postman**: Import [Spotter_Fuel_Route_Optimizer.postman_collection.json](file:///c:/Users/rithi/Desktop/Spotter-Fuel-Optimizer/postman/Spotter_Fuel_Route_Optimizer.postman_collection.json) and ensure `base_url` is set to `http://127.0.0.1:8000`.

---

## Running Tests & Benchmarks

```zsh
python manage.py check
python manage.py makemigrations --check
python manage.py test -v 2
```

Latest verified suite run: **`Ran 24 tests in 3.291s — OK`**.

Run the live OSRM/Nominatim performance benchmark:

```zsh
python scripts/benchmark_api.py
```

---

## Troubleshooting & Attribution

- **OSRM `503` / Timeout**: Public OSRM (`router.project-osrm.org`) is a demo server without uptime guarantees; retry briefly or point `OSRM_BASE_URL` to a local/private OSRM container.
- **No Feasible Route (`422`)**: Occurs when no geocoded CSV station exists near the origin or within `500` miles along the configured `25`-mile corridor (e.g., central California). Optionally pass `"corridor_miles": 40` for sparse corridors.
- **Attribution**: Map tiles & Nominatim geocoding © OpenStreetMap contributors; driving routes powered by OSRM; bulk station geocoding & US boundary geometries from the U.S. Census Bureau.
