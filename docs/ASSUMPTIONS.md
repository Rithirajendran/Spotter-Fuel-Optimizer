# Assumptions, Dataset Limitations & Attribution

## 1. Vehicle & Fuel Model Assumptions

1. **Empty-Start Tank Assumption**: The vehicle begins every trip at mile `0.0` with an empty usable tank. It must purchase starting fuel at an eligible origin-area fuel station within `25.0` miles of the route start before traveling further.
2. **No Free Initial Fuel**: Starting fuel is explicitly priced using the selected origin-area station's actual retail CSV price and included in `total_fuel_cost_usd`.
3. **Exact Segment Purchasing**: At each selected station (starting purchase and intermediate stops), the vehicle purchases the exact fuel quantity (`segment_miles / 10.0`) required to reach the next selected station or destination, ensuring:
   - `total_gallons_purchased == total_distance_miles / 10.0`
   - No segment exceeds `500.0` miles (`MAX_RANGE_MILES = 500`, `FUEL_EFFICIENCY_MPG = 10`).
4. **Origin-Corridor Boundary**: Because origin coordinates may be in a city center without an in-city truckstop in the OPIS dataset, any station along the first `25.0` miles of the route (default `max_origin_detour_miles = 25.0`) is eligible as the starting purchase point.
5. **Multiple Price Rows Per OPIS Station ID**: The raw CSV contains `7,505` unique US rows across `6,626` unique `OPIS Truckstop ID` values (some stations publish multiple rack/retail price records). The pipeline deduplicates exact 7-column duplicates (`26` rows) while preserving distinct rack/price rows and deduplicating candidate station IDs by cheapest price along the route when needed.

## 2. Dataset Characteristics & Limitations

Source file: `fuel-prices-for-be-assessment.csv`

- **Total rows**: `8,151` across `7` columns (`OPIS Truckstop ID`, `Truckstop Name`, `Address`, `City`, `State`, `Rack ID`, `Retail Price`).
- **Exact duplicates removed**: `26` rows (all in Illinois).
- **Canadian records filtered**: `620` rows across 9 provinces/territories (`AB: 180`, `BC: 121`, `MB: 42`, `NB: 4`, `NS: 6`, `ON: 217`, `QC: 6`, `SK: 36`, `YT: 8`).
- **Retained US records**: `7,505` rows covering **48 US states** (`AK`, `DC`, and `HI` are absent from the supplied dataset).
- **Missing coordinates**: The source CSV contains no latitude/longitude or ZIP code columns, and the majority of street addresses are highway exit descriptions (e.g., `I-45, EXIT 271`) rather than numbered street addresses.
- **Geocoding coverage**:
  - Official US Census `addressbatch` geocoder matched `777` unique stations (`81` `Census_Exact`, `507` `Census_Non_Exact`, `279` `Census_Normalized_Non_Exact` across DB rows).
  - Offline recovery against the official 2024 US Census National Places Gazetteer (`32,333` US places) resolved `5,490` unique highway-exit stations to municipal place centroids (`6,235` total DB records tagged `Census_Gazetteer_Place_Fallback`).
  - Total geocoded DB records: **`7,102 / 7,505` (`94.63%`)**; **`394` unmatched** (`Census_No_Match`), **`9` ambiguous** (`Census_Tie`).
  - **Regional sparsity example**: California has only `16` records in the CSV. Consequently, short-corridor trips in regions lacking truckstops (such as downtown Los Angeles to San Francisco with a 25-mile corridor) honestly return HTTP `422 Unprocessable Entity` (`infeasible_fuel_route`).

## 3. Routing & Spatial Limitations

1. **Estimated Detour Distance**: To adhere to the strict target of **one OSRM request per uncached trip**, candidate stations are projected geometrically onto the OSRM `LineString`. Distance between a station and the route centerline (`estimated_distance_from_route_miles`) is reported as a Haversine straight-line distance and explicitly labeled `"detour_distance_status": "estimated_straight_line"` — it is **not** claimed to be exact turn-by-turn off-highway driving distance.
2. **Public Demo Services**:
   - **OSRM (`https://router.project-osrm.org`)**: Free demo endpoint without a production SLA; configurable via `OSRM_BASE_URL` for self-hosted OSRM instances.
   - **Nominatim (`https://nominatim.openstreetmap.org`)**: Subject to OpenStreetMap usage policy (1 request/sec throttle, custom `User-Agent`, cached results). Not used for bulk CSV geocoding.

## 4. Attribution

- Map tiles (configurable, defaulting to Esri World Street Map): `Tiles © Esri — Sources: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), NOSTRA, © OpenStreetMap contributors, and the GIS User Community`
- Forward geocoding data (Nominatim): `© OpenStreetMap contributors`
- Driving directions: OSRM (`Project OSRM`)
- US boundary polygons & Gazetteer/Batch geocoding: U.S. Census Bureau
