"""OSRM driving distance and time collector to nearest Indian town / district HQ."""

from __future__ import annotations

import logging
from typing import Any

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from area_engine.collectors.base import haversine_km
from area_engine.config import EngineConfig
from area_engine.gate.lgd_lookup import load_lgd_reference
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

logger = logging.getLogger(__name__)

SOURCE_NAME = "OSRM Routing (OpenStreetMap road network)"
DATASET_VERSION = "osrm-v1"


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=1, max=4), reraise=True)
def _query_osrm(lat1: float, lon1: float, lat2: float, lon2: float, config: EngineConfig) -> dict[str, Any]:
    url = f"{config.osrm_base_url}/route/v1/driving/{lon1},{lat1};{lon2},{lat2}"
    resp = requests.get(
        url,
        params={"overview": "false"},
        headers={"User-Agent": config.user_agent},
        timeout=config.http_timeout_sec,
    )
    resp.raise_for_status()
    return resp.json()


def _nearest_town_hq(lat: float, lon: float, config: EngineConfig) -> dict[str, Any]:
    ref = load_lgd_reference(str(config.data_dir / "lgd_districts.json"))
    best = None
    best_d = 1e9
    for rec in ref.get("districts", []):
        d = haversine_km(lat, lon, rec["hq_lat"], rec["hq_lon"])
        if d < best_d:
            best_d = d
            best = rec
    return best or {"hq_name": "District HQ", "hq_lat": lat, "hq_lon": lon}


def collect_routing(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Compute real driving distance and duration to the nearest reference town / district HQ."""
    town = _nearest_town_hq(lat, lon, config)
    town_name = town["hq_name"]
    key = make_cache_key(lat, lon, "osrm_routing", DATASET_VERSION, extra=town_name)
    cached = cache.get(key)

    if cached is None:
        try:
            data = _query_osrm(lat, lon, town["hq_lat"], town["hq_lon"], config)
            routes = data.get("routes", [])
            if not routes:
                raise ValueError(f"OSRM returned no routes ({data.get('code')}).")
            route = routes[0]
            dist_km = round(float(route["distance"]) / 1000.0, 2)
            dur_min = round(float(route["duration"]) / 60.0, 1)
            cached = {
                "status": "found",
                "drive_dist_town_km": dist_km,
                "drive_time_town_min": dur_min,
                "town_name": town_name,
                "source": SOURCE_NAME,
                "dataset_date": "live",
                "reason": None,
            }
            cache.set(key, "osrm_routing", DATASET_VERSION, cached, "found", config.ttl_osrm_sec)
            cache.record_source_health("osrm_routing", "ok", dataset_date="live")
        except Exception as exc:
            logger.warning("OSRM routing failed for (%s, %s): %s", lat, lon, exc)
            cache.record_source_health("osrm_routing", "error", error=str(exc))
            cached = {
                "status": "unknown",
                "reason": f"OSRM routing error: {exc}",
                "source": SOURCE_NAME,
                "dataset_date": "live",
            }
            cache.set(key, "osrm_routing", DATASET_VERSION, cached, "unknown", config.ttl_failure_sec)

    src = cached.get("source", SOURCE_NAME)
    ds_date = cached.get("dataset_date", "live")
    if cached.get("status") != "found":
        reason = cached.get("reason") or "OSRM routing unavailable"
        return {
            "drive_dist_town_km": make_unknown_feature("drive_dist_town_km", src, reason, ds_date, "km"),
            "drive_time_town_min": make_unknown_feature("drive_time_town_min", src, reason, ds_date, "min"),
        }

    detail = f"Nearest reference town/HQ: {cached.get('town_name', town_name)}"
    return {
        "drive_dist_town_km": make_feature("drive_dist_town_km", cached["drive_dist_town_km"], src, ds_date, "km", detail),
        "drive_time_town_min": make_feature("drive_time_town_min", cached["drive_time_town_min"], src, ds_date, "min", detail),
    }
