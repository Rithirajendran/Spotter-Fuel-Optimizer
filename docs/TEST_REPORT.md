# Automated Test & Verification Report

## 1. Automated Unit & Integration Test Suite (`manage.py test`)

Command executed after final optimization & service edits:

```bash
python manage.py check
python manage.py makemigrations --check
python manage.py migrate
python manage.py test -v 2
```

Observed results:
- `manage.py check`: `System check identified no issues (0 silenced).`
- `manage.py makemigrations --check`: `No changes detected`
- `manage.py test -v 2`: **`Ran 24 tests in 3.291s — OK`** (0 failures, 0 skipped, 0 errors; external HTTP requests to OSRM/Nominatim/Census mocked in unit tests).

### Test Coverage Breakdown (24 Tests)

| Module | Tests | Areas Verified |
| --- | ---: | --- |
| `apps/common/tests/test_boundaries.py` | 2 | US Census polygon containment passes US cities (`NYC`, `Miami`, `Seattle`, `El Paso`, `Detroit`); rejects `Toronto`, `Vancouver`, `Windsor ON`, `Fort Erie ON`, `Tijuana MX`, `Juarez MX`, and ocean points. |
| `apps/fuel_stations/tests/test_csv_pipeline.py` | 3 | CSV column validation (`ValueError` on missing columns), US-only/Canadian filtering, duplicate removal, invalid price/ID rejection, idempotent import preserving existing geocoded coordinates. |
| `apps/fuel_stations/tests/test_census_geocoder.py` | 4 | Batch CSV formatting & highway-exit normalization, `(lon, lat)` Census response parsing, matched/unmatched/tie/outside-US persistence, network timeout graceful failure marking. |
| `apps/fuel_stations/tests/test_spatial_discovery.py` | 1 | 25-mile corridor filtering, route projection ordering by `route_progress_miles`, station deduplication. |
| `apps/optimization/tests/test_dynamic_programming.py` | 7 | Single-segment trips, multi-stop `<= 500 mi` verification, mathematically proven **DP beats greedy trap** counterexample, empty-start fuel purchase inclusion, duplicate route positions & deterministic tie-breaking, infeasible missing origin (`InfeasibleFuelRouteError`), `> 500 mi` gap infeasibility (`InfeasibleFuelRouteError`). |
| `apps/routing/tests/test_osrm_and_location.py` | 4 | Address & coordinate validation, US boundary rejection, OSRM GeoJSON & `1609.344 m/mi` conversion, OSRM HTTP `400`/`503`/timeout retry limits & custom exception mapping, route cache hit preventing second external call (`0` new OSRM calls). |
| `apps/routing/tests/test_api_endpoints.py` | 3 | `GET /api/v1/health/`, `GET /api/v1/fuel-stations/`, `GET /api/v1/schema/`, `GET /`, `POST /api/v1/route/optimize/` address & coordinate requests, HTTP `400` out-of-US/invalid payload rejection, cache hit behavior (`cached=True`, `routing_api_calls=0`). |

---

## 2. Live External API & Performance Benchmark (`scripts/benchmark_api.py`)

Executed against SQLite (`7,505` records, `7,102` geocoded), `LocMemCache`, live Nominatim, and live public OSRM:

| Route Case | Input Type | Distance (mi) | Duration (min) | Gallons | Total Cost (USD) | Intermediate Stops | Max Segment (mi) | Uncached Time (OSRM calls) | Cached Time (OSRM calls) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Dallas, TX -> Houston, TX | Address | 238.48 | 253.38 | 23.848 | `$65.72` | 0 | 238.48 | 3,153.58 ms (`1`) | 111.69 ms (`0`) |
| Chicago, IL -> Atlanta, GA | Coords | 684.40 | 800.97 | 68.440 | `$201.99` | 3 | 296.37 | 2,658.96 ms (`1`) | 869.41 ms (`0`) |
| Dallas, TX -> Chicago, IL | Coords | 968.60 | 1,030.69 | 96.860 | `$275.40` | 2 | 486.56 | 2,215.40 ms (`1`) | 885.61 ms (`0`) |
| Miami, FL -> New York, NY | Coords | 1,278.58 | 1,449.45 | 127.858 | `$383.13` | 10 | 497.64 | 2,602.95 ms (`1`) | 929.98 ms (`0`) |

Negative & Endpoint Checks Verified via Django `APIClient`:
- `GET /api/v1/health/` -> HTTP `200` (`7505` total, `7102` geocoded)
- `GET /api/v1/fuel-stations/?state=TX&page=1` -> HTTP `200` (`25` results on page 1, `790` total TX records)
- `GET /api/v1/fuel-stations/8/` -> HTTP `200` (`CIRCLE K #2612042`, Jarrell, TX)
- `GET /api/v1/schema/` -> HTTP `200` (`10,675` bytes OpenAPI schema)
- `GET /api/v1/docs/` -> HTTP `200` (Swagger UI)
- `GET /` -> HTTP `200` (Leaflet interactive map HTML)
- `POST /api/v1/route/optimize/` invalid payload (`{"origin": {}}`) -> HTTP `400` (`validation_error`)
- `POST /api/v1/route/optimize/` Toronto -> Dallas -> HTTP `400` (`outside_us_bounds`)
- `POST /api/v1/route/optimize/` LA -> SF (25-mi corridor) -> HTTP `422` (`infeasible_fuel_route`)

## 3. Infrastructure Caveat

PostgreSQL/PostGIS and Docker were not installed on the local build machine, so all runtime tests and benchmarks above executed on the documented SQLite + `LocMemCache` configuration. PostgreSQL/PostGIS and Redis Docker integration are configured in `config/settings/base.py`, `Dockerfile`, and `docker-compose.yml` for execution in a Docker/PostGIS environment.
