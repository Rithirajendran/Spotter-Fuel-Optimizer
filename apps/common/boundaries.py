"""Geographic US boundary validation using US Census Cartographic Boundary polygons."""

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

from django.conf import settings
from shapely.geometry import Point, shape
from shapely.prepared import prep
from shapely.strtree import STRtree

from apps.common.constants import STATE_NAME_TO_CODE

logger = logging.getLogger(__name__)


class USBoundaryIndex:
    """Spatial index over US state polygons (50 states + DC) for exact US containment checks."""

    def __init__(self, geojson_path: Path):
        if not geojson_path.exists():
            raise FileNotFoundError(
                f"US boundary GeoJSON file not found at {geojson_path}. "
                "Cannot perform geographic US boundary validation."
            )
        with geojson_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)

        self._geometries = []
        self._prepared = []
        self._state_codes: list[str] = []
        self._state_names: list[str] = []

        for feature in data.get("features", []):
            props = feature.get("properties") or {}
            name = (props.get("NAME") or props.get("name") or "").strip()
            code = STATE_NAME_TO_CODE.get(name.lower())
            # Exclude territories like Puerto Rico; enforce 50 states + DC
            if not code:
                continue
            geom = shape(feature["geometry"])
            self._geometries.append(geom)
            self._prepared.append(prep(geom))
            self._state_codes.append(code)
            self._state_names.append(name)

        self._tree = STRtree(self._geometries)
        logger.info("Loaded US boundary index with %d state/DC polygons.", len(self._geometries))

    def find_state(self, latitude: float, longitude: float) -> Optional[str]:
        """Return 2-letter US state code if (lat, lon) falls inside US boundaries, else None."""
        pt = Point(longitude, latitude)
        candidate_indices = self._tree.query(pt)
        for idx in candidate_indices:
            if self._prepared[idx].covers(pt):
                return self._state_codes[idx]
        return None

    def is_within_us(self, latitude: float, longitude: float) -> bool:
        """Return True if coordinate is inside the 50 US states or DC."""
        return self.find_state(latitude, longitude) is not None


@lru_cache(maxsize=1)
def get_us_boundary_index() -> USBoundaryIndex:
    """Return cached singleton USBoundaryIndex."""
    return USBoundaryIndex(Path(settings.US_BOUNDARIES_GEOJSON_PATH))
