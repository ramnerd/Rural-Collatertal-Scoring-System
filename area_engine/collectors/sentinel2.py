"""Sentinel-2 L2A collector via Earth Search STAC (cloud-masked 12-month median indices)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pystac_client

from area_engine.collectors.base import read_cog_window
from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

logger = logging.getLogger(__name__)

SOURCE_NAME = "Copernicus Sentinel-2 L2A (Earth Search AWS STAC)"
DATASET_VERSION = "sentinel-2-l2a-12m"

# SCL classes to KEEP (vegetation=4, not-vegetated=5, water=6, unclassified=7)
# Excludes cloud shadows(3), medium/high prob clouds(8,9), thin cirrus(10), snow(11), saturated/nodata(0,1,2)
VALID_SCL_CLASSES = (4, 5, 6, 7)


def _fetch_sentinel2_metrics(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, Any]:
    key = make_cache_key(lat, lon, "sentinel2", DATASET_VERSION)
    cached = cache.get(key)
    if cached is not None:
        return cached

    try:
        catalog = pystac_client.Client.open(config.earth_search_stac_url)
        end_dt = datetime.now(timezone.utc)
        start_dt = end_dt - timedelta(days=365)
        dt_range = f"{start_dt.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end_dt.strftime('%Y-%m-%dT%H:%M:%SZ')}"

        search = catalog.search(
            collections=["sentinel-2-l2a"],
            intersects={"type": "Point", "coordinates": [lon, lat]},
            datetime=dt_range,
            query={"eo:cloud_cover": {"lt": 20}},
            max_items=6,
        )
        items = list(search.items())
        if not items:
            payload = {
                "status": "not_found_in_map_data",
                "reason": "No Sentinel-2 L2A scenes with <20% cloud cover in the last 12 months.",
                "source": SOURCE_NAME,
                "dataset_date": end_dt.strftime("%Y-%m-%d"),
            }
            cache.set(key, "sentinel2", DATASET_VERSION, payload, "not_found_in_map_data", config.ttl_sentinel2_sec)
            return payload

        ndvi_vals, ndbi_vals, mndwi_vals, bsi_vals = [], [], [], []
        latest_date = None

        # Use up to 4 clearest scenes for a robust cloud-masked composite
        items_sorted = sorted(items, key=lambda it: it.properties.get("eo:cloud_cover", 100))[:4]
        for item in items_sorted:
            dt_str = (item.properties.get("datetime") or "")[:10]
            if dt_str and (latest_date is None or dt_str > latest_date):
                latest_date = dt_str

            assets = item.assets
            if not all(k in assets for k in ("green", "red", "nir", "swir16", "blue", "scl")):
                continue

            scl, _, _ = read_cog_window(assets["scl"].href, lat, lon, radius_m=200.0)
            green, _, _ = read_cog_window(assets["green"].href, lat, lon, radius_m=200.0)
            red, _, _ = read_cog_window(assets["red"].href, lat, lon, radius_m=200.0)
            nir, _, _ = read_cog_window(assets["nir"].href, lat, lon, radius_m=200.0)
            swir, _, _ = read_cog_window(assets["swir16"].href, lat, lon, radius_m=200.0)
            blue, _, _ = read_cog_window(assets["blue"].href, lat, lon, radius_m=200.0)

            # Align shapes to smallest window (SCL is 20m, B02/B03/B04/B08 are 10m, B11 is 20m)
            min_h = min(scl.shape[0], green.shape[0], red.shape[0], nir.shape[0], swir.shape[0], blue.shape[0])
            min_w = min(scl.shape[1], green.shape[1], red.shape[1], nir.shape[1], swir.shape[1], blue.shape[1])
            if min_h == 0 or min_w == 0:
                continue

            scl_c = scl[:min_h, :min_w]
            mask = np.isin(scl_c, VALID_SCL_CLASSES)
            if np.sum(mask) < 4:
                continue

            g = green[:min_h, :min_w][mask].astype(np.float32)
            r = red[:min_h, :min_w][mask].astype(np.float32)
            n = nir[:min_h, :min_w][mask].astype(np.float32)
            s = swir[:min_h, :min_w][mask].astype(np.float32)
            b = blue[:min_h, :min_w][mask].astype(np.float32)

            eps = 1e-6
            ndvi = (n - r) / (n + r + eps)
            ndbi = (s - n) / (s + n + eps)
            mndwi = (g - s) / (g + s + eps)
            bsi = ((s + r) - (n + b)) / ((s + r) + (n + b) + eps)

            ndvi_vals.append(float(np.nanmedian(ndvi)))
            ndbi_vals.append(float(np.nanmedian(ndbi)))
            mndwi_vals.append(float(np.nanmedian(mndwi)))
            bsi_vals.append(float(np.nanmedian(bsi)))

        if not ndvi_vals:
            payload = {
                "status": "unknown",
                "reason": "All candidate Sentinel-2 scenes were cloud/shadow masked over the 200 m window.",
                "source": SOURCE_NAME,
                "dataset_date": latest_date or end_dt.strftime("%Y-%m-%d"),
            }
            cache.set(key, "sentinel2", DATASET_VERSION, payload, "unknown", config.ttl_failure_sec)
            return payload

        ndvi_med = round(float(np.median(ndvi_vals)), 4)
        ndbi_med = round(float(np.median(ndbi_vals)), 4)
        mndwi_med = round(float(np.median(mndwi_vals)), 4)
        bsi_med = round(float(np.median(bsi_vals)), 4)

        payload = {
            "status": "found",
            "ndvi_median": ndvi_med,
            "ndbi_median": ndbi_med,
            "mndwi_median": mndwi_med,
            "bsi_median": bsi_med,
            "scenes_used": len(ndvi_vals),
            "dataset_date": latest_date or end_dt.strftime("%Y-%m-%d"),
            "source": SOURCE_NAME,
            "reason": None,
        }
        cache.set(key, "sentinel2", DATASET_VERSION, payload, "found", config.ttl_sentinel2_sec)
        cache.record_source_health("sentinel2", "ok", dataset_date=payload["dataset_date"])
        return payload
    except Exception as exc:
        logger.warning("Sentinel-2 fetch failed for (%s, %s): %s", lat, lon, exc)
        cache.record_source_health("sentinel2", "error", error=str(exc))
        payload = {
            "status": "unknown",
            "reason": f"Sentinel-2 STAC/COG error: {exc}",
            "source": SOURCE_NAME,
            "dataset_date": None,
        }
        cache.set(key, "sentinel2", DATASET_VERSION, payload, "unknown", config.ttl_failure_sec)
        return payload


def collect_sentinel2(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Return Sentinel-2 spectral indices as FeatureRecords."""
    res = _fetch_sentinel2_metrics(lat, lon, config, cache)
    src = res.get("source", SOURCE_NAME)
    ds_date = res.get("dataset_date")

    if res.get("status") != "found":
        reason = res.get("reason") or "Sentinel-2 unavailable"
        status = "not_found_in_map_data" if res.get("status") == "not_found_in_map_data" else "unknown"
        return {
            "s2_ndvi_median": make_unknown_feature("s2_ndvi_median", src, reason, ds_date, "index", status),
            "s2_ndbi_median": make_unknown_feature("s2_ndbi_median", src, reason, ds_date, "index", status),
            "s2_mndwi_median": make_unknown_feature("s2_mndwi_median", src, reason, ds_date, "index", status),
            "s2_bsi_median": make_unknown_feature("s2_bsi_median", src, reason, ds_date, "index", status),
        }

    detail = f"200 m window, {res.get('scenes_used', 1)} cloud-masked scenes"
    return {
        "s2_ndvi_median": make_feature("s2_ndvi_median", res["ndvi_median"], src, ds_date, "index", detail, 20.0),
        "s2_ndbi_median": make_feature("s2_ndbi_median", res["ndbi_median"], src, ds_date, "index", detail, 20.0),
        "s2_mndwi_median": make_feature("s2_mndwi_median", res["mndwi_median"], src, ds_date, "index", detail, 20.0),
        "s2_bsi_median": make_feature("s2_bsi_median", res["bsi_median"], src, ds_date, "index", detail, 20.0),
    }
