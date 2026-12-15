# Architecture Overview

Spotter Fuel Route Optimizer is built with a modular Django + Django REST Framework architecture that separates data ingestion, bulk geocoding, spatial corridor discovery, external routing/geocoding clients, and dynamic programming fuel optimization.

## Directory & Module Layout

```text
Spotter-Fuel-Route-Optimizer/
├── config/
│   ├── settings/
│   │   ├── base.py           # Environment-driven config (SQLite fallback or PostGIS, LocMem or Redis)
│   │   ├── local.py          # Development overrides
│   │   └── production.py     # Security headers & strict production toggles
│   ├── urls.py               # Root URL router (Map UI + /api/v1/...)
│   ├── wsgi.py / asgi.py
├── apps/
│   ├── common/
│   │   ├── constants.py      # 500 mi max range, 10 MPG, 1609.344 m/mi, US state/Canadian codes
│   │   ├── exceptions.py     # Custom API & domain exceptions + consistent DRF error envelope
│   │   └── boundaries.py     # Shapely STRtree index over Census 5m US state/DC GeoJSON polygons
│   ├── fuel_stations/
│   │   ├── models.py         # FuelStation & IngestionRun models with unique SHA-256 record_hash
│   │   ├── services/
│   │   │   ├── csv_pipeline.py     # Idempotent Pandas validation, US-only filter, deduplication
│   │   │   ├── census_geocoder.py  # US Census batch geocoder + Gazetteer highway-exit recovery
│   │   │   └── spatial.py          # Corridor pre-filter, projection onto route, mileage progress
│   │   └── management/commands/    # validate_fuel_data, import_fuel_stations, geocode_fuel_stations
│   ├── routing/
│   │   ├── clients/
│   │   │   ├── base.py       # Abstract RoutingProvider interface & RouteResult DTO
│   │   │   ├── osrm.py       # Public OSRM driving client (timeout, bounded retries, error mapping)
│   │   │   └── nominatim.py  # Policy-compliant Nominatim client (User-Agent, 1.1s throttle, cache)
│   │   ├── services/
│   │   │   ├── location_service.py        # Address/coord normalization & US boundary enforcement
│   │   │   ├── routing_service.py         # Cache-first routing wrapper (1 OSRM call uncached, 0 cached)
│   │   │   └── route_optimizer_service.py # End-to-end orchestration from request to response
│   │   ├── serializers.py    # Input & OpenAPI schema serializers
│   │   ├── views.py          # Health, RouteOptimize, FuelStation endpoints, MapTemplateView
│   │   └── urls.py
│   └── optimization/
│       ├── algorithms/
│       │   └── dynamic_programming.py     # Global min-cost feasible fuel-stop DP solver
│       └── services/
│           └── fuel_calculator.py         # Segment gallon & cost breakdown with Decimal precision
├── templates/map/index.html  # Leaflet.js + OpenStreetMap dashboard template
├── static/css/map.css        # Responsive dashboard styling
├── static/js/map.js          # Fetch client, polyline rendering, colored stop markers & popups
├── scripts/benchmark_api.py  # Live OSRM/Nominatim & DP latency benchmark runner
├── data/boundaries/          # Census state GeoJSON & 2024 Census Places Gazetteer archive
├── postman/                  # Postman v2.1 collection
├── docs/                     # Architecture, algorithm math, assumptions, test report, Loom script
├── Dockerfile                # Python 3.11 + GDAL/PROJ/libpq container
└── docker-compose.yml        # PostGIS + Redis + Django multi-container stack
```

## Request Lifecycle (`POST /api/v1/route/optimize/`)

```mermaid
flowchart LR
    A["Client Request (Address or Coords)"] --> B["DRF Serializer Validation"]
    B --> C["LocationService + Nominatim (cached)"]
    C --> D["USBoundaryIndex (Shapely Polygon Check)"]
    D --> E["RoutingService (Cache Hit -> 0 calls, Miss -> 1 OSRM call)"]
    E --> F["Spatial Station Discovery (25-mi Corridor, DB Box + Shapely Projection)"]
    F --> G["Dynamic Programming Fuel Optimizer (<= 500 mi segments, 10 MPG)"]
    G --> H["FuelCalculator (Decimal Gallon & USD Summary)"]
    H --> I["JSON API Response + Leaflet Map Rendering"]
```

## Key Architectural Decisions

1. **Zero per-station routing calls**: External routing is invoked at most **once** per uncached origin-destination pair using OSRM `overview=full&geometries=geojson&steps=false&alternatives=false`. Route-based station positions and distances from the route are calculated geometrically in Python from the returned `LineString`.
2. **Offline bulk station geocoding**: All 7,505 unique US fuel station records are validated, deduplicated, and geocoded ahead of time via management commands, eliminating runtime station geocoding latency during route optimization.
3. **Database portability**: `FuelStation` stores indexed `latitude`/`longitude` floats and a GeoJSON Point `JSONField`, enabling identical migrations on SQLite (local fallback without GDAL) and PostgreSQL/PostGIS (production/Docker via `DB_ENGINE=postgis`).
4. **Polygon-based US membership**: Instead of a rectangular bounding box (which falsely admits southern Ontario cities such as Toronto and Windsor as well as northern Mexico), `USBoundaryIndex` evaluates exact point-in-polygon containment against 51 US Census 5m state/DC boundary geometries via `shapely.STRtree`.
