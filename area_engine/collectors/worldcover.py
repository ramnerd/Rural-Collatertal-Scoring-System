"""ESA WorldCover 10 m collector via Microsoft Planetary Computer STAC."""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import planetary_computer
import pystac_client

from area_engine.collectors.base import read_cog_point, read_cog_window
from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

logger = logging.getLogger(__name__)

# ESA WorldCover v200 classes:
# 10=Tree, 20=Shrubland, 30=Grassland, 40=Cropland, 50=Built-up,
# 60=Bare/sparse, 70=Snow/ice, 80=Permanent water, 90=Herbaceous wetland, 95=Mangroves, 100=Moss/lichen
DATASET_VERSION = "esa-worldcover-2021-v200"
SOURCE_NAME = "ESA WorldCover 10 m (Microsoft Planetary Computer STAC)"


def fetch_worldcover_point_and_buffer(
    lat: float,
    lon: float,
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, Any]:
    """Fetch WorldCover point class and 500 m land-cover percentages, cached in SQLite."""
    key = make_cache_key(lat, lon, "worldcover", DATASET_VERSION)
    cached = cache.get(key)
    if cached is not None:
        return cached

    try:
        catalog = pystac_client.Client.open(
            config.planetary_computer_stac_url,
            modifier=planetary_computer.sign_inplace,
        )
        search = catalog.search(
            collections=["esa-worldcover"],
            intersects={"type": "Point", "coordinates": [lon, lat]},
            max_items=1,
        )
        items = list(search.items())
        if not items:
            payload = {
                "status": "not_found_in_map_data",
                "point_class": None,
                "reason": "No ESA WorldCover tile found for coordinates.",
                "source": SOURCE_NAME,
                "dataset_date": "2021-01-01",
            }
            cache.set(key, "worldcover", DATASET_VERSION, payload, "not_found_in_map_data", config.ttl_worldcover_sec)
            return payload

        item = items[0]
        ds_date = (item.properties.get("datetime") or "2021-01-01")[:10]
        href = item.assets["map"].href

        point_val = read_cog_point(href, lat, lon)
        arr, res_m, nodata = read_cog_window(href, lat, lon, radius_m=500.0)
        valid = arr[arr != (nodata if nodata is not None else 0)]
        total = int(valid.size)

        if total == 0:
            raise ValueError("WorldCover 500m window contained zero valid pixels.")

        builtup_pct = round(float(np.sum(valid == 50)) / total * 100.0, 2)
        tree_pct = round(float(np.sum(valid == 10)) / total * 100.0, 2)
        crop_pct = round(float(np.sum(valid == 40)) / total * 100.0, 2)
        water_pct = round(float(np.sum(valid == 80)) / total * 100.0, 2)

        payload = {
            "status": "found",
            "point_class": int(point_val) if point_val is not None else None,
            "builtup_pct": builtup_pct,
            "tree_pct": tree_pct,
            "crop_pct": crop_pct,
            "water_pct": water_pct,
            "resolution_m": round(res_m, 1),
            "source": SOURCE_NAME,
            "dataset_date": ds_date,
            "reason": None,
        }
        cache.set(key, "worldcover", DATASET_VERSION, payload, "found", config.ttl_worldcover_sec)
        cache.record_source_health("worldcover", "ok", dataset_date=ds_date)
        return payload
    except Exception as exc:
        logger.warning("WorldCover fetch failed for (%s, %s): %s", lat, lon, exc)
        cache.record_source_health("worldcover", "error", error=str(exc))
        payload = {
            "status": "unknown",
            "point_class": None,
            "reason": f"WorldCover STAC/COG error: {exc}",
            "source": SOURCE_NAME,
            "dataset_date": "2021-01-01",
        }
        cache.set(key, "worldcover", DATASET_VERSION, payload, "unknown", config.ttl_failure_sec)
        return payload


def collect_worldcover(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Return WorldCover FeatureRecords for the feature store."""
    res = fetch_worldcover_point_and_buffer(lat, lon, config, cache)
    ds_date = res.get("dataset_date")
    src = res.get("source", SOURCE_NAME)

    if res.get("status") != "found":
        reason = res.get("reason") or "WorldCover data unavailable"
        status = "not_found_in_map_data" if res.get("status") == "not_found_in_map_data" else "unknown"
        return {
            "worldcover_builtup_pct": make_unknown_feature("worldcover_builtup_pct", src, reason, ds_date, "%", status),
            "worldcover_tree_pct": make_unknown_feature("worldcover_tree_pct", src, reason, ds_date, "%", status),
            "worldcover_crop_pct": make_unknown_feature("worldcover_crop_pct", src, reason, ds_date, "%", status),
            "worldcover_water_pct": make_unknown_feature("worldcover_water_pct", src, reason, ds_date, "%", status),
        }

    res_m = res.get("resolution_m", 10.0)
    return {
        "worldcover_builtup_pct": make_feature("worldcover_builtup_pct", res["builtup_pct"], src, ds_date, "%", "500 m radius", res_m),
        "worldcover_tree_pct": make_feature("worldcover_tree_pct", res["tree_pct"], src, ds_date, "%", "500 m radius", res_m),
        "worldcover_crop_pct": make_feature("worldcover_crop_pct", res["crop_pct"], src, ds_date, "%", "500 m radius", res_m),
        "worldcover_water_pct": make_feature("worldcover_water_pct", res["water_pct"], src, ds_date, "%", "500 m radius", res_m),
    }
