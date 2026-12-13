"""OpenStreetMap amenities, building density, and environmental nuisance collector."""

from __future__ import annotations

import logging
from typing import Any, Optional

import requests
from shapely.geometry import Point

from area_engine.collectors.base import make_metric_transformer, post_overpass
from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

logger = logging.getLogger(__name__)

SOURCE_NAME = "OpenStreetMap (Overpass API)"
FALLBACK_SOURCE_NAME = "OpenStreetMap (Photon POI Search)"
DATASET_VERSION = "osm-amenities-v2"


def _classify_element(tags: dict[str, str]) -> list[str]:
    cats = []
    am = tags.get("amenity", "")
    rw = tags.get("railway", "")
    hw = tags.get("highway", "")
    shop = tags.get("shop", "")
    lu = tags.get("landuse", "")
    pw = tags.get("power", "")

    if am in ("school", "college", "kindergarten"):
        cats.append("school")
    if am in ("hospital", "clinic", "doctors", "pharmacy"):
        cats.append("hospital")
    if am in ("bank", "atm"):
        cats.append("bank_atm")
    if am == "marketplace" or shop in ("supermarket", "mall", "general", "department_store"):
        cats.append("market")
    if am == "police":
        cats.append("police")
    if am == "post_office":
        cats.append("post_office")
    if rw == "station":
        cats.append("railway_station")
    if am == "bus_station" or hw == "bus_stop":
        cats.append("bus_stand")
    if lu in ("industrial", "landfill", "quarry") or pw == "line" or rw == "rail":
        cats.append("nuisance")
    return cats


def _fallback_amenities_photon(lat: float, lon: float, config: EngineConfig) -> dict[str, Any]:
    """Real-data OSM POI fallback using Photon when Overpass mirrors are overloaded."""
    transformer = make_metric_transformer(lat, lon)
    origin_pt = Point(transformer.transform(lon, lat))

    queries = {
        "school": ("school", 15.0),
        "hospital": ("hospital", 15.0),
        "bank_atm": ("bank", 15.0),
        "market": ("market", 15.0),
        "railway_station": ("railway station", 15.0),
        "bus_stand": ("bus stand", 15.0),
        "police": ("police station", 15.0),
        "post_office": ("post office", 15.0),
        "nuisance": ("industrial", 3.0),
    }

    nearest: dict[str, dict[str, Any]] = {}
    any_success = False

    for cat, (q_term, max_km) in queries.items():
        try:
            r = requests.get(
                "https://photon.komoot.io/api/",
                params={"q": q_term, "lat": lat, "lon": lon, "limit": 5},
                headers={"User-Agent": config.user_agent},
                timeout=10.0,
            )
            if not r.ok:
                continue
            any_success = True
            for feat in r.json().get("features", []):
                props = feat.get("properties", {})
                if props.get("countrycode") and props.get("countrycode").upper() != "IN":
                    continue
                coords = feat.get("geometry", {}).get("coordinates")
                if not coords or len(coords) < 2:
                    continue
                d_km = float(origin_pt.distance(Point(transformer.transform(coords[0], coords[1])))) / 1000.0
                if d_km <= max_km:
                    if cat not in nearest or d_km < nearest[cat]["dist_km"]:
                        nearest[cat] = {"dist_km": round(d_km, 2), "name": props.get("name") or q_term}
        except Exception as exc:
            logger.debug("Photon POI fallback error for %s: %s", cat, exc)

    if not any_success:
        return {"status": "unknown", "reason": "Overpass and Photon POI lookups failed."}

    return {
        "status": "found",
        "nearest": nearest,
        "building_count_500m": None,
        "source": FALLBACK_SOURCE_NAME,
        "dataset_date": "live",
        "reason": None,
    }


def _fetch_osm_amenities(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, Any]:
    key = make_cache_key(lat, lon, "osm_amenities", DATASET_VERSION)
    cached = cache.get(key)
    if cached is not None:
        return cached

    query = f"""
    [out:json][timeout:8];
    (
      nwr["amenity"~"^(school|college|hospital|clinic|bank|atm|marketplace|police|post_office|bus_station)$"](around:15000,{lat},{lon});
      nwr["shop"~"^(supermarket|mall)$"](around:15000,{lat},{lon});
      nwr["railway"="station"](around:15000,{lat},{lon});
      node["highway"="bus_stop"](around:10000,{lat},{lon});
      way["building"](around:500,{lat},{lon});
      nwr["landuse"~"^(industrial|landfill|quarry)$"](around:3000,{lat},{lon});
      way["power"="line"](around:1000,{lat},{lon});
      way["railway"="rail"](around:1000,{lat},{lon});
    );
    out center tags;
    """
    try:
        data = post_overpass(query, config)
        elements = data.get("elements", [])
        transformer = make_metric_transformer(lat, lon)
        origin_pt = Point(transformer.transform(lon, lat))

        nearest: dict[str, tuple[float, Optional[str]]] = {}
        building_count_500m = 0

        for el in elements:
            tags = el.get("tags", {})
            if "building" in tags:
                building_count_500m += 1
                continue

            center = el.get("center") or ({"lat": el["lat"], "lon": el["lon"]} if "lat" in el else None)
            if not center:
                continue

            pt_metric = Point(transformer.transform(center["lon"], center["lat"]))
            dist_km = float(origin_pt.distance(pt_metric)) / 1000.0
            label = tags.get("name") or tags.get("amenity") or tags.get("landuse") or tags.get("power") or tags.get("railway")

            for cat in _classify_element(tags):
                if cat not in nearest or dist_km < nearest[cat][0]:
                    nearest[cat] = (dist_km, label)

        payload = {
            "status": "found",
            "nearest": {k: {"dist_km": round(v[0], 2), "name": v[1]} for k, v in nearest.items()},
            "building_count_500m": building_count_500m,
            "source": SOURCE_NAME,
            "dataset_date": "live",
            "reason": None,
        }
        cache.set(key, "osm_amenities", DATASET_VERSION, payload, "found", config.ttl_osm_sec)
        cache.record_source_health("osm_amenities", "ok", dataset_date="live")
        return payload
    except Exception as exc:
        logger.warning("Overpass amenities failed for (%s, %s): %s; trying Photon POI fallback.", lat, lon, exc)
        fb = _fallback_amenities_photon(lat, lon, config)
        if fb.get("status") == "found":
            cache.set(key, "osm_amenities", DATASET_VERSION, fb, "found", config.ttl_osm_sec)
            cache.record_source_health("osm_amenities", "ok", dataset_date="live")
            return fb

        cache.record_source_health("osm_amenities", "error", error=str(exc))
        payload = {
            "status": "unknown",
            "reason": f"Overpass API error: {exc}",
            "source": SOURCE_NAME,
            "dataset_date": "live",
        }
        cache.set(key, "osm_amenities", DATASET_VERSION, payload, "unknown", config.ttl_failure_sec)
        return payload


def collect_osm_amenities(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Return amenity distances, building density, and nuisance proximity FeatureRecords."""
    res = _fetch_osm_amenities(lat, lon, config, cache)
    src = res.get("source", SOURCE_NAME)
    ds_date = res.get("dataset_date", "live")

    mapping = {
        "school": "dist_school_km",
        "hospital": "dist_hospital_km",
        "bank_atm": "dist_bank_atm_km",
        "market": "dist_market_km",
        "police": "dist_police_km",
        "post_office": "dist_post_office_km",
        "railway_station": "dist_railway_station_km",
        "bus_stand": "dist_bus_stand_km",
        "nuisance": "dist_nuisance_km",
    }

    if res.get("status") != "found":
        reason = res.get("reason") or "OSM amenities unavailable"
        out = {feat: make_unknown_feature(feat, src, reason, ds_date, "km") for feat in mapping.values()}
        out["building_count_500m"] = make_unknown_feature("building_count_500m", src, reason, ds_date, "count")
        return out

    nearest = res.get("nearest", {})
    out: dict[str, FeatureRecord] = {}
    for cat, feat_name in mapping.items():
        if cat in nearest:
            out[feat_name] = make_feature(
                feat_name, nearest[cat]["dist_km"], src, ds_date, "km", nearest[cat].get("name")
            )
        elif cat == "nuisance":
            out[feat_name] = make_feature(
                feat_name, 3.0, src, ds_date, "km", "No mapped industrial/nuisance site within 3 km"
            )
        else:
            out[feat_name] = make_unknown_feature(
                feat_name,
                src,
                "not found in map data within 15 km",
                ds_date,
                "km",
                "not_found_in_map_data",
            )

    bcount = res.get("building_count_500m")
    if bcount is not None:
        out["building_count_500m"] = make_feature(
            "building_count_500m", bcount, src, ds_date, "count", "OSM buildings within 500 m"
        )
    else:
        out["building_count_500m"] = make_unknown_feature(
            "building_count_500m", src, "Building footprint count requires Overpass (currently overloaded)", ds_date, "count"
        )
    return out
