# 5-Minute Loom Demonstration Script

**Target Duration**: <= 5:00 minutes
**Setup before recording**: Terminal open in project root with `.venv` active, Postman open to the `Spotter Fuel Route Optimizer API v1` collection, and browser tabs open at `http://127.0.0.1:8000/` (Map UI) and `http://127.0.0.1:8000/api/v1/docs/` (Swagger UI).

---

### `00:00 - 00:30` | Introduction & Problem Overview
- **On screen**: GitHub repo / README overview + Map UI at `http://127.0.0.1:8000/`.
- **Talking points**:
  > "Hi, this is my submission for the Spotter Backend Django Engineer Assessment — the Spotter Fuel Route Optimizer. Given any US origin and destination by address or coordinates, the API computes a real driving route, selects cost-optimal fuel stops from the supplied OPIS company CSV while obeying a strict 500-mile maximum driving range and 10 MPG fuel efficiency, calculates total fuel gallons and USD cost, and visualizes everything on an interactive Leaflet map — making only one external OSRM routing call per uncached trip."

---

### `00:30 - 01:10` | Django Architecture & CSV Ingestion Dataset
- **On screen**: Show modular project tree (`apps/fuel_stations`, `apps/routing`, `apps/optimization`, `apps/common`) and run `python manage.py validate_fuel_data` or highlight `data/reports/validation_report.json`.
- **Talking points**:
  > "The codebase separates concerns cleanly across `common`, `fuel_stations`, `routing`, and `optimization`. When inspecting the supplied CSV (`8,151` rows), our idempotent Pandas pipeline detects and removes `26` exact duplicate rows, filters out `620` Canadian provincial rows across 9 provinces, and persists `7,505` US records spanning 48 represented US states — without ever fabricating data or prices."

---

### `01:10 - 02:00` | Bulk Geocoding, US Boundary Validation & OSRM Routing
- **On screen**: Show `apps/fuel_stations/services/census_geocoder.py`, `apps/common/boundaries.py`, and `apps/routing/clients/osrm.py`.
- **Talking points**:
  > "Because the CSV has no coordinates and mostly uses highway-exit strings like `I-45, EXIT 271`, we built a two-stage offline geocoding pipeline using the official US Census `addressbatch` API followed by an offline recovery pass against the 2024 US Census National Places Gazetteer, reaching `7,102` of `7,505` records (`94.63%`) ahead of time so API requests never geocode stations at runtime. Incoming origin and destination requests are validated against 51 US Census state/DC GeoJSON polygons via Shapely — rejecting non-US points like Toronto or Tijuana instead of relying on a coarse bounding box — and then routed with a single call to OSRM with route caching enabled."

---

### `02:00 - 03:00` | Dynamic Programming Optimizer & 500-Mile Constraint
- **On screen**: Show `apps/optimization/algorithms/dynamic_programming.py`.
- **Talking points**:
  > "Rather than a greedy heuristic that gets trapped picking a slightly cheaper local station before an expensive desert stretch, we model candidate stations sorted along the route as a Directed Acyclic Graph and run a Dynamic Programming shortest-path solver with exact `Decimal` route positions. We enforce an empty-tank start assumption — meaning the initial fuel purchase at an eligible origin-area station is explicitly priced and included — and verify every transition segment is `<= 500` miles at `10 MPG`, minimizing total USD cost globally."

---

### `03:00 - 04:20` | Live Postman Demo & Interactive Map
- **On screen**:
  1. Postman: Send `GET /api/v1/health/`, then `POST /api/v1/route/optimize/` for **Dallas, TX -> Houston, TX** (`238.48 mi`, `0` intermediate stops, `23.848 gal`, `$65.72`, `routing_api_calls: 1`). Re-send immediately to show `cached: true`, `routing_api_calls: 0`.
  2. Postman: Send **Dallas -> Chicago** (`968.60 mi`, `2` intermediate stops, `96.86 gal`, `$275.40`, max segment `486.56 mi`) and **Toronto -> Dallas** (`400 outside_us_bounds`).
  3. Browser: Switch to `http://127.0.0.1:8000/`, run **Miami, FL** -> **New York, NY** (or **Dallas, TX** -> **Chicago, IL**), inspect the OSRM route polyline, color-coded starting/intermediate stop markers, and station popups showing actual CSV prices and segment costs. Also show `/api/v1/docs/` Swagger UI.

---

### `04:20 - 05:00` | Automated Tests, Documentation & Wrap-Up
- **On screen**: Terminal running `python manage.py test` (`24 tests OK` in ~3.3s), plus `README.md` & `docs/`.
- **Talking points**:
  > "Everything is backed by 24 automated tests covering CSV ingestion, Census parsing, Shapely US boundary validation, DP vs greedy counterexamples, mocked OSRM/Nominatim error and retry paths, caching, and API schemas — all passing with zero warnings. Complete documentation, OpenAPI schemas, Docker Compose PostGIS config, and the Postman collection are all in the repository. Thank you for watching!"
