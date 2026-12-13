"""CGWB Dynamic Ground Water Resources collector."""

from __future__ import annotations

from typing import Optional

from area_engine.config import EngineConfig
from area_engine.gate.lgd_lookup import lookup_lgd_codes
from area_engine.store.cache import CacheStore
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

SOURCE_NAME = "Central Ground Water Board (CGWB) Dynamic Ground Water Assessment"
DATASET_DATE = "2023-11-01"


def collect_groundwater(
    state: Optional[str],
    district: Optional[str],
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, FeatureRecord]:
    """Return CGWB groundwater extraction category (Safe / Semi-Critical / Critical / Over-Exploited)."""
    _, _, rec = lookup_lgd_codes(state, district, config)
    if rec and rec.get("cgwb_category"):
        cache.record_source_health("cgwb", "ok", dataset_date=DATASET_DATE)
        return {
            "cgwb_groundwater_category": make_feature(
                "cgwb_groundwater_category",
                rec["cgwb_category"],
                SOURCE_NAME,
                DATASET_DATE,
                "category",
                f"Assessment unit: {rec['district']} district",
            )
        }

    reason = f"CGWB block/district category not present in local table for {district or 'unknown district'}."
    return {
        "cgwb_groundwater_category": make_unknown_feature(
            "cgwb_groundwater_category", SOURCE_NAME, reason, DATASET_DATE, "category"
        )
    }
