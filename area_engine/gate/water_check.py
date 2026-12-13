"""Land vs water gate check using India land polygon + ESA WorldCover 10 m pixel class."""

from __future__ import annotations

import logging
from typing import Any

from area_engine.collectors.worldcover import fetch_worldcover_point_and_buffer
from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore

logger = logging.getLogger(__name__)


def check_land_vs_water(
    lat: float,
    lon: float,
    in_india_polygon: bool | None,
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, Any]:
    """Verify location is on land.

    Per Roadmap Section 6:
    Point-in-polygon on the land boundary, confirmed with the WorldCover class
    at the exact pixel (class 80 = permanent water). Either says water -> stop.
    """
    if in_india_polygon is False:
        return {
            "is_land": False,
            "worldcover_class": None,
            "reason": "Point lies outside the India land boundary polygon (ocean or foreign territory).",
            "source": "Natural Earth 1:50m India boundary",
            "dataset_date": "2024-01-01",
            "status": "found",
        }

    wc = fetch_worldcover_point_and_buffer(lat, lon, config, cache)
    wc_class = wc.get("point_class")
    if wc.get("status") == "found" and wc_class is not None:
        if int(wc_class) == 80:
            return {
                "is_land": False,
                "worldcover_class": 80,
                "reason": "ESA WorldCover 10 m classifies the exact pixel as Permanent Water Bodies (class 80).",
                "source": wc.get("source", "ESA WorldCover 10m (Planetary Computer)"),
                "dataset_date": wc.get("dataset_date", "2021-01-01"),
                "status": "found",
            }
        return {
            "is_land": True,
            "worldcover_class": int(wc_class),
            "reason": None,
            "source": wc.get("source", "ESA WorldCover 10m (Planetary Computer)"),
            "dataset_date": wc.get("dataset_date", "2021-01-01"),
            "status": "found",
        }

    # WorldCover unavailable or failed; rely on India land polygon if True
    if in_india_polygon is True:
        return {
            "is_land": True,
            "worldcover_class": None,
            "reason": f"Land boundary confirmed; WorldCover pixel check unavailable ({wc.get('reason')}).",
            "source": "Natural Earth 1:50m India boundary (WorldCover unavailable)",
            "dataset_date": "2024-01-01",
            "status": "found",
        }

    return {
        "is_land": None,
        "worldcover_class": None,
        "reason": "Unable to verify land vs water (both boundary and WorldCover unavailable).",
        "source": "Location Gate",
        "dataset_date": None,
        "status": "unknown",
    }
