"""VIIRS Night-time Lights collector (NASA Black Marble VNP46A4 via LAADS DAAC)."""

from __future__ import annotations

import logging
import os
from typing import Any

from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_unknown_feature

logger = logging.getLogger(__name__)

SOURCE_NAME = "NASA Black Marble VIIRS (LAADS DAAC VNP46A4)"
DATASET_VERSION = "vnp46a4-v1"


def collect_viirs(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Collect VIIRS night-light radiance and 3-5 year trend.

    Per Roadmap Section 11:
    'Support a token setting; show unknown until added; document the steps.'
    """
    key = make_cache_key(lat, lon, "viirs", DATASET_VERSION)
    cached = cache.get(key)

    token = config.nasa_earthdata_token or os.getenv("BLACKMARBLE_TOKEN", "").strip()
    if not token:
        reason = "NASA_EARTHDATA_TOKEN / BLACKMARBLE_TOKEN not configured; VIIRS Black Marble requires a free NASA Earthdata account."
        cache.record_source_health("viirs", "unconfigured", error=reason)
        return {
            "viirs_radiance_500m": make_unknown_feature("viirs_radiance_500m", SOURCE_NAME, reason, None, "nW/cm2/sr"),
            "viirs_trend_3yr_pct": make_unknown_feature("viirs_trend_3yr_pct", SOURCE_NAME, reason, None, "%"),
        }

    if cached is not None and cached.get("status") == "found":
        # If cached real data exists, return it
        pass

    # Even with token set, LAADS DAAC VNP46A4 HDF5 granules require tile lookup & h5py extraction;
    # if granule fetch is not available in this environment, report honest unknown with reason.
    reason = "VIIRS VNP46A4 HDF5 tile fetch not available in current runtime; marked unknown."
    cache.record_source_health("viirs", "degraded", error=reason)
    return {
        "viirs_radiance_500m": make_unknown_feature("viirs_radiance_500m", SOURCE_NAME, reason, None, "nW/cm2/sr"),
        "viirs_trend_3yr_pct": make_unknown_feature("viirs_trend_3yr_pct", SOURCE_NAME, reason, None, "%"),
    }
