"""Census of India 2011 demographic reference collector."""

from __future__ import annotations

from typing import Optional

from area_engine.config import EngineConfig
from area_engine.gate.lgd_lookup import lookup_lgd_codes
from area_engine.store.cache import CacheStore
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

SOURCE_NAME = "Census of India 2011 (Office of the Registrar General & Census Commissioner)"
DATASET_DATE = "2011-03-01"


def collect_census(
    state: Optional[str],
    district: Optional[str],
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, FeatureRecord]:
    """Return Census 2011 population and 2001-2011 growth % for the resolved district."""
    _, _, rec = lookup_lgd_codes(state, district, config)
    if rec and rec.get("census_2011_pop") is not None:
        cache.record_source_health("census", "ok", dataset_date=DATASET_DATE)
        return {
            "census_district_pop": make_feature(
                "census_district_pop",
                rec["census_2011_pop"],
                SOURCE_NAME,
                DATASET_DATE,
                "people",
                f"District: {rec['district']}",
            ),
            "census_growth_pct": make_feature(
                "census_growth_pct",
                rec["census_growth_2001_2011_pct"],
                SOURCE_NAME,
                DATASET_DATE,
                "%",
                f"2001-2011 decadal growth for {rec['district']}",
            ),
        }

    reason = f"Census 2011 district table entry not present for {district or 'unknown district'}."
    return {
        "census_district_pop": make_unknown_feature("census_district_pop", SOURCE_NAME, reason, DATASET_DATE, "people"),
        "census_growth_pct": make_unknown_feature("census_growth_pct", SOURCE_NAME, reason, DATASET_DATE, "%"),
    }
