"""Land use and planning context collector (local master plans or verified valuer input)."""

from __future__ import annotations

from typing import Optional

from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

SOURCE_NAME = "State Master Plan / Valuer Verified Input"


def collect_landuse(
    valuer_land_use_zone: Optional[str] = None,
    valuer_land_use_source: Optional[str] = None,
    valuer_land_use_date: Optional[str] = None,
) -> dict[str, FeatureRecord]:
    """Return land-use zone if supplied with a verified source; otherwise mark unknown."""
    if valuer_land_use_zone and valuer_land_use_source:
        return {
            "land_use_zone": make_feature(
                "land_use_zone",
                valuer_land_use_zone,
                valuer_land_use_source,
                valuer_land_use_date or "valuer-input",
                "zone",
                "Verified valuer input",
            )
        }

    return {
        "land_use_zone": make_unknown_feature(
            "land_use_zone",
            SOURCE_NAME,
            "Digital master plan / Bhuvan thematic layer not available; requires valuer verification.",
            None,
            "zone",
        )
    }
