"""Copernicus DEM GLO-30 collector: elevation, slope, TPI, low-lying index, and HAND."""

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

SOURCE_NAME = "Copernicus DEM GLO-30 (Planetary Computer STAC)"
DATASET_VERSION = "cop-dem-glo-30-v1"


def _fetch_dem_metrics(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, Any]:
    key = make_cache_key(lat, lon, "copernicus_dem", DATASET_VERSION)
    cached = cache.get(key)
    if cached is not None:
        return cached

    try:
        catalog = pystac_client.Client.open(
            config.planetary_computer_stac_url,
            modifier=planetary_computer.sign_inplace,
        )
        search = catalog.search(
            collections=["cop-dem-glo-30"],
            intersects={"type": "Point", "coordinates": [lon, lat]},
            max_items=1,
        )
        items = list(search.items())
        if not items:
            payload = {
                "status": "not_found_in_map_data",
                "reason": "No Copernicus DEM GLO-30 tile found for coordinates.",
                "source": SOURCE_NAME,
                "dataset_date": "2021-04-22",
            }
            cache.set(key, "copernicus_dem", DATASET_VERSION, payload, "not_found_in_map_data", config.ttl_dem_sec)
            return payload

        item = items[0]
        ds_date = (item.properties.get("datetime") or "2021-04-22")[:10]
        href = item.assets["data"].href

        dem, res_m, nodata = read_cog_window(href, lat, lon, radius_m=500.0)
        dem_f = dem.astype(np.float64)
        if nodata is not None:
            dem_f[dem_f == float(nodata)] = np.nan

        if dem_f.size == 0 or np.all(np.isnan(dem_f)):
            raise ValueError("DEM window has no valid elevation pixels.")

        cy, cx = dem_f.shape[0] // 2, dem_f.shape[1] // 2
        center_elev = float(dem_f[cy, cx])
        if np.isnan(center_elev):
            center_elev = float(np.nanmedian(dem_f))

        # Slope in degrees at center using central finite differences
        dy, dx = np.gradient(dem_f, max(1.0, res_m))
        slope_rad = np.arctan(np.sqrt(dx[cy, cx] ** 2 + dy[cy, cx] ** 2))
        slope_deg = float(np.degrees(slope_rad))
        if np.isnan(slope_deg):
            slope_deg = 0.0

        # Topographic Position Index (center minus neighborhood mean)
        neigh_mean = float(np.nanmean(dem_f))
        tpi_m = center_elev - neigh_mean

        # Low-lying index: fraction of 500 m neighborhood strictly higher than center
        valid_vals = dem_f[~np.isnan(dem_f)]
        low_lying_index = float(np.sum(valid_vals > center_elev) / max(1, valid_vals.size))

        # Local Height Above Nearest Drainage (HAND proxy: height above 5th percentile local channel floor)
        local_drainage_floor = float(np.nanpercentile(valid_vals, 5))
        hand_m = max(0.0, center_elev - local_drainage_floor)

        payload = {
            "status": "found",
            "elevation_m": round(center_elev, 2),
            "slope_deg": round(slope_deg, 2),
            "tpi_m": round(tpi_m, 2),
            "low_lying_index": round(low_lying_index, 3),
            "hand_m": round(hand_m, 2),
            "resolution_m": round(res_m, 1),
            "source": SOURCE_NAME,
            "dataset_date": ds_date,
            "reason": None,
        }
        cache.set(key, "copernicus_dem", DATASET_VERSION, payload, "found", config.ttl_dem_sec)
        cache.record_source_health("copernicus_dem", "ok", dataset_date=ds_date)
        return payload
    except Exception as exc:
        logger.warning("Copernicus DEM fetch failed for (%s, %s): %s", lat, lon, exc)
        cache.record_source_health("copernicus_dem", "error", error=str(exc))
        payload = {
            "status": "unknown",
            "reason": f"Copernicus DEM error: {exc}",
            "source": SOURCE_NAME,
            "dataset_date": "2021-04-22",
        }
        cache.set(key, "copernicus_dem", DATASET_VERSION, payload, "unknown", config.ttl_failure_sec)
        return payload


def collect_dem_terrain(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Return terrain & flood-topography FeatureRecords."""
    res = _fetch_dem_metrics(lat, lon, config, cache)
    src = res.get("source", SOURCE_NAME)
    ds_date = res.get("dataset_date")

    if res.get("status") != "found":
        reason = res.get("reason") or "DEM unavailable"
        status = "not_found_in_map_data" if res.get("status") == "not_found_in_map_data" else "unknown"
        return {
            "elevation_m": make_unknown_feature("elevation_m", src, reason, ds_date, "m", status),
            "slope_deg": make_unknown_feature("slope_deg", src, reason, ds_date, "deg", status),
            "tpi_m": make_unknown_feature("tpi_m", src, reason, ds_date, "m", status),
            "low_lying_index": make_unknown_feature("low_lying_index", src, reason, ds_date, "ratio", status),
            "hand_m": make_unknown_feature("hand_m", src, reason, ds_date, "m", status),
        }

    res_m = res.get("resolution_m", 30.0)
    return {
        "elevation_m": make_feature("elevation_m", res["elevation_m"], src, ds_date, "m", "MSL", res_m),
        "slope_deg": make_feature("slope_deg", res["slope_deg"], src, ds_date, "deg", "3x3 finite diff", res_m),
        "tpi_m": make_feature("tpi_m", res["tpi_m"], src, ds_date, "m", "500 m neighborhood", res_m),
        "low_lying_index": make_feature("low_lying_index", res["low_lying_index"], src, ds_date, "ratio", "Fraction higher in 500 m", res_m),
        "hand_m": make_feature("hand_m", res["hand_m"], src, ds_date, "m", "Height above local 5th-pct drainage", res_m),
    }
