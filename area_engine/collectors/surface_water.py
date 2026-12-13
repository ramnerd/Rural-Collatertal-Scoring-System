"""JRC Global Surface Water collector via Planetary Computer STAC (flood-history proxy)."""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import planetary_computer
import pystac_client

from area_engine.collectors.base import read_cog_window
from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

logger = logging.getLogger(__name__)

SOURCE_NAME = "JRC Global Surface Water (Planetary Computer STAC)"
DATASET_VERSION = "jrc-gsw-v1-4"


def _fetch_surface_water(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, Any]:
    key = make_cache_key(lat, lon, "jrc_gsw", DATASET_VERSION)
    cached = cache.get(key)
    if cached is not None:
        return cached

    try:
        catalog = pystac_client.Client.open(
            config.planetary_computer_stac_url,
            modifier=planetary_computer.sign_inplace,
        )
        search = catalog.search(
            collections=["jrc-gsw"],
            intersects={"type": "Point", "coordinates": [lon, lat]},
            max_items=1,
        )
        items = list(search.items())
        if not items:
            payload = {
                "status": "not_found_in_map_data",
                "reason": "No JRC Global Surface Water tile found for coordinates.",
                "source": SOURCE_NAME,
                "dataset_date": "2021-12-31",
            }
            cache.set(key, "jrc_gsw", DATASET_VERSION, payload, "not_found_in_map_data", config.ttl_surface_water_sec)
            return payload

        item = items[0]
        ds_date = (item.properties.get("datetime") or "2021-12-31")[:10]

        occ_href = item.assets["occurrence"].href
        ext_href = item.assets["extent"].href

        occ, res_m, _ = read_cog_window(occ_href, lat, lon, radius_m=500.0)
        ext, _, _ = read_cog_window(ext_href, lat, lon, radius_m=1000.0)

        # JRC occurrence is 0..100 (255 = nodata)
        occ_valid = occ[occ <= 100]
        occ_water_pct = round(float(np.sum(occ_valid > 10)) / max(1, occ_valid.size) * 100.0, 2)

        # JRC max extent: 1 = water ever detected (1984-2021), 0 = no water, 255 = nodata
        ext_valid = ext[ext <= 1]
        max_extent_pct = round(float(np.sum(ext_valid == 1)) / max(1, ext_valid.size) * 100.0, 2)

        payload = {
            "status": "found",
            "jrc_water_occurrence_500m_pct": occ_water_pct,
            "jrc_max_extent_1km_pct": max_extent_pct,
            "resolution_m": round(res_m, 1),
            "source": SOURCE_NAME,
            "dataset_date": ds_date,
            "reason": None,
        }
        cache.set(key, "jrc_gsw", DATASET_VERSION, payload, "found", config.ttl_surface_water_sec)
        cache.record_source_health("jrc_gsw", "ok", dataset_date=ds_date)
        return payload
    except Exception as exc:
        logger.warning("JRC GSW fetch failed for (%s, %s): %s", lat, lon, exc)
        cache.record_source_health("jrc_gsw", "error", error=str(exc))
        payload = {
            "status": "unknown",
            "reason": f"JRC GSW STAC/COG error: {exc}",
            "source": SOURCE_NAME,
            "dataset_date": "2021-12-31",
        }
        cache.set(key, "jrc_gsw", DATASET_VERSION, payload, "unknown", config.ttl_failure_sec)
        return payload


def collect_surface_water(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Return JRC surface water FeatureRecords."""
    res = _fetch_surface_water(lat, lon, config, cache)
    src = res.get("source", SOURCE_NAME)
    ds_date = res.get("dataset_date")

    if res.get("status") != "found":
        reason = res.get("reason") or "JRC GSW unavailable"
        status = "not_found_in_map_data" if res.get("status") == "not_found_in_map_data" else "unknown"
        return {
            "jrc_water_occurrence_500m_pct": make_unknown_feature("jrc_water_occurrence_500m_pct", src, reason, ds_date, "%", status),
            "jrc_max_extent_1km_pct": make_unknown_feature("jrc_max_extent_1km_pct", src, reason, ds_date, "%", status),
        }

    res_m = res.get("resolution_m", 30.0)
    return {
        "jrc_water_occurrence_500m_pct": make_feature(
            "jrc_water_occurrence_500m_pct",
            res["jrc_water_occurrence_500m_pct"],
            src,
            ds_date,
            "%",
            "Pixels with >10% historical water occurrence in 500 m",
            res_m,
        ),
        "jrc_max_extent_1km_pct": make_feature(
            "jrc_max_extent_1km_pct",
            res["jrc_max_extent_1km_pct"],
            src,
            ds_date,
            "%",
            "Max historical water extent (1984-2021) in 1 km",
            res_m,
        ),
    }
