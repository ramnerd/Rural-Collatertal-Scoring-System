"""Coastline distance and IMD/NDMA cyclone hazard collector."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

from shapely.geometry import Point, shape
from shapely.ops import transform

from area_engine.collectors.base import make_metric_transformer
from area_engine.config import EngineConfig
from area_engine.gate.lgd_lookup import load_lgd_reference, lookup_lgd_codes
from area_engine.store.cache import CacheStore
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

COAST_SOURCE = "Natural Earth 1:50m Coastline (data/india_coastline.geojson)"
IMD_SOURCE = "IMD / NDMA Cyclone Hazard Atlas"
DATASET_DATE = "2024-01-01"


@lru_cache(maxsize=4)
def _load_coastline_geoms(path_str: str):
    path = Path(path_str)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [shape(f["geometry"]) for f in data.get("features", []) if f.get("geometry")]


def collect_coast_cyclone(
    lat: float,
    lon: float,
    state: Optional[str],
    district: Optional[str],
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, FeatureRecord]:
    """Compute exact metric distance to Indian coastline and IMD cyclone hazard class."""
    out: dict[str, FeatureRecord] = {}

    geoms = _load_coastline_geoms(str(config.data_dir / "india_coastline.geojson"))
    if geoms:
        transformer = make_metric_transformer(lat, lon)
        pt_m = Point(transformer.transform(lon, lat))
        min_dist_km = min(pt_m.distance(transform(transformer.transform, g)) for g in geoms) / 1000.0
        out["dist_coast_km"] = make_feature(
            "dist_coast_km", round(min_dist_km, 2), COAST_SOURCE, DATASET_DATE, "km", "Metric distance to coastline"
        )
        cache.record_source_health("coastline", "ok", dataset_date=DATASET_DATE)
    else:
        out["dist_coast_km"] = make_unknown_feature(
            "dist_coast_km", COAST_SOURCE, "Local coastline file missing.", DATASET_DATE, "km"
        )

    _, _, rec = lookup_lgd_codes(state, district, config)
    if rec and rec.get("cyclone_hazard"):
        out["cyclone_hazard"] = make_feature(
            "cyclone_hazard",
            rec["cyclone_hazard"],
            IMD_SOURCE,
            DATASET_DATE,
            "class",
            f"Coastal district={rec.get('coastal_district')}",
        )
        cache.record_source_health("imd_cyclone", "ok", dataset_date=DATASET_DATE)
    else:
        ref = load_lgd_reference(str(config.data_dir / "lgd_districts.json"))
        norm_state = " ".join((state or "").upper().split())
        st_info = ref.get("states", {}).get(norm_state)
        if st_info is not None:
            hazard = "Moderate" if st_info.get("coastal") else "Low"
            out["cyclone_hazard"] = make_feature(
                "cyclone_hazard",
                hazard,
                IMD_SOURCE,
                DATASET_DATE,
                "class",
                f"State-level coastal={st_info.get('coastal')}",
            )
        else:
            out["cyclone_hazard"] = make_unknown_feature(
                "cyclone_hazard", IMD_SOURCE, "District/state not resolved for cyclone hazard.", DATASET_DATE, "class"
            )

    return out
