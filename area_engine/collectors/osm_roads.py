"""OpenStreetMap road & highway connectivity collector (Overpass + OSRM/Photon fallback)."""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

import requests
from shapely.geometry import LineString, Point
from shapely.ops import transform

from area_engine.collectors.base import make_metric_transformer, post_overpass
from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

logger = logging.getLogger(__name__)

SOURCE_NAME = "OpenStreetMap (Overpass API)"
FALLBACK_SOURCE_NAME = "OpenStreetMap (Photon / OSRM Nearest)"
DATASET_VERSION = "osm-roads-v2"

NH_RE = re.compile(r"\bNH[\s\-]*\d+[A-Z]*\b", re.IGNORECASE)
SH_RE = re.compile(r"\bSH[\s\-]*\d+[A-Z]*\b", re.IGNORECASE)


def _extract_ref_match(ref_str: Optional[str], pattern: re.Pattern[str]) -> Optional[str]:
    if not ref_str:
        return None
    m = pattern.search(ref_str)
    if m:
        return re.sub(r"\s+", "-", m.group(0).upper())
    return None


def _fallback_roads_photon_osrm(lat: float, lon: float, config: EngineConfig) -> dict[str, Any]:
    """Real-data OSM fallback using OSRM Nearest + Photon when Overpass mirrors return 502/504."""
    transformer = make_metric_transformer(lat, lon)
    origin_pt = Point(transformer.transform(lon, lat))

    nh_dist_km: Optional[float] = None
    nh_ref: Optional[str] = None
    sh_dist_km: Optional[float] = None
    sh_ref: Optional[str] = None
    major_dist_km: Optional[float] = None
    major_detail: Optional[str] = None
    access_type: Optional[str] = None

    # 1. OSRM nearest road segment
    try:
        r = requests.get(
            f"{config.osrm_base_url}/nearest/v1/driving/{lon},{lat}",
            params={"number": 5},
            headers={"User-Agent": config.user_agent},
            timeout=10.0,
        )
        if r.ok:
            for wp in r.json().get("waypoints", []):
                loc = wp.get("location")
                if not loc or len(loc) < 2:
                    continue
                d_km = float(origin_pt.distance(Point(transformer.transform(loc[0], loc[1])))) / 1000.0
                name = (wp.get("name") or "").strip()
                if access_type is None:
                    access_type = name or "mapped road"
                nh_m = _extract_ref_match(name, NH_RE)
                sh_m = _extract_ref_match(name, SH_RE)
                if nh_m and (nh_dist_km is None or d_km < nh_dist_km):
                    nh_dist_km, nh_ref = d_km, nh_m
                if sh_m and (sh_dist_km is None or d_km < sh_dist_km):
                    sh_dist_km, sh_ref = d_km, sh_m
                if name and (major_dist_km is None or d_km < major_dist_km):
                    major_dist_km, major_detail = d_km, name
    except Exception as exc:
        logger.debug("OSRM nearest fallback error: %s", exc)

    # 2. Photon OSM search for nearby National & State Highways within 25 km
    for q, pat, is_nh in [("NH", NH_RE, True), ("National Highway", NH_RE, True), ("SH", SH_RE, False)]:
        try:
            r = requests.get(
                "https://photon.komoot.io/api/",
                params={"q": q, "lat": lat, "lon": lon, "limit": 10},
                headers={"User-Agent": config.user_agent},
                timeout=10.0,
            )
            if not r.ok:
                continue
            for feat in r.json().get("features", []):
                props = feat.get("properties", {})
                if props.get("countrycode") and props.get("countrycode").upper() != "IN":
                    continue
                coords = feat.get("geometry", {}).get("coordinates")
                if not coords or len(coords) < 2:
                    continue
                d_km = float(origin_pt.distance(Point(transformer.transform(coords[0], coords[1])))) / 1000.0
                if d_km > 25.0:
                    continue
                label = " ".join(str(props.get(k) or "") for k in ("name", "street", "osm_value"))
                m = _extract_ref_match(label, pat)
                if is_nh and m and (nh_dist_km is None or d_km < nh_dist_km):
                    nh_dist_km, nh_ref = d_km, m
                if not is_nh and m and (sh_dist_km is None or d_km < sh_dist_km):
                    sh_dist_km, sh_ref = d_km, m
                if (props.get("osm_key") == "highway") and (major_dist_km is None or d_km < major_dist_km):
                    major_dist_km, major_detail = d_km, props.get("name") or m or "highway"
        except Exception as exc:
            logger.debug("Photon highway fallback error: %s", exc)

    if nh_dist_km is None and major_dist_km is None and access_type is None:
        return {"status": "unknown", "reason": "Overpass and OSRM/Photon road lookups failed."}

    return {
        "status": "found",
        "dist_nearest_nh_km": round(nh_dist_km, 2) if nh_dist_km is not None else None,
        "nh_ref": nh_ref,
        "dist_nearest_sh_km": round(sh_dist_km, 2) if sh_dist_km is not None else None,
        "sh_ref": sh_ref,
        "dist_nearest_major_road_km": round(major_dist_km, 2) if major_dist_km is not None else None,
        "major_detail": major_detail,
        "access_road_type": access_type,
        "source": FALLBACK_SOURCE_NAME,
        "dataset_date": "live",
        "reason": None,
    }


def _fetch_osm_roads(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, Any]:
    key = make_cache_key(lat, lon, "osm_roads", DATASET_VERSION)
    cached = cache.get(key)
    if cached is not None:
        return cached

    query = f"""
    [out:json][timeout:8];
    (
      way["highway"~"^(motorway|trunk|primary)$"](around:15000,{lat},{lon});
      way["highway"="secondary"](around:5000,{lat},{lon});
      way["highway"](around:250,{lat},{lon});
    );
    out center tags;
    """
    try:
        data = post_overpass(query, config)
        elements = data.get("elements", [])
        transformer = make_metric_transformer(lat, lon)
        origin_pt = Point(transformer.transform(lon, lat))

        nh_dist_km: Optional[float] = None
        nh_ref: Optional[str] = None
        sh_dist_km: Optional[float] = None
        sh_ref: Optional[str] = None
        major_dist_km: Optional[float] = None
        major_detail: Optional[str] = None
        access_dist_m: Optional[float] = None
        access_type: Optional[str] = None

        for el in elements:
            if el.get("type") != "way":
                continue
            geom_pts = el.get("geometry") or []
            center = el.get("center")
            if len(geom_pts) >= 2:
                coords = [(p["lon"], p["lat"]) for p in geom_pts]
                geom_metric = transform(transformer.transform, LineString(coords))
            elif center and "lat" in center and "lon" in center:
                geom_metric = Point(transformer.transform(center["lon"], center["lat"]))
            else:
                continue
            dist_m = float(origin_pt.distance(geom_metric))
            dist_km = dist_m / 1000.0

            tags = el.get("tags", {})
            hw = tags.get("highway", "")
            ref = tags.get("ref", "")
            name = tags.get("name", "")

            if hw in ("motorway", "trunk", "primary"):
                nh_match = _extract_ref_match(ref, NH_RE)
                if nh_match and (nh_dist_km is None or dist_km < nh_dist_km):
                    nh_dist_km = dist_km
                    nh_ref = nh_match

            if hw in ("motorway", "trunk", "primary", "secondary"):
                sh_match = _extract_ref_match(ref, SH_RE)
                if sh_match and (sh_dist_km is None or dist_km < sh_dist_km):
                    sh_dist_km = dist_km
                    sh_ref = sh_match

                if major_dist_km is None or dist_km < major_dist_km:
                    major_dist_km = dist_km
                    major_detail = ref or name or hw

            if dist_m <= 250.0 and hw not in ("footway", "path", "steps"):
                if access_dist_m is None or dist_m < access_dist_m:
                    access_dist_m = dist_m
                    surface = tags.get("surface")
                    access_type = f"{hw} ({surface})" if surface else hw

        payload = {
            "status": "found",
            "dist_nearest_nh_km": round(nh_dist_km, 2) if nh_dist_km is not None else None,
            "nh_ref": nh_ref,
            "dist_nearest_sh_km": round(sh_dist_km, 2) if sh_dist_km is not None else None,
            "sh_ref": sh_ref,
            "dist_nearest_major_road_km": round(major_dist_km, 2) if major_dist_km is not None else None,
            "major_detail": major_detail,
            "access_road_type": access_type,
            "source": SOURCE_NAME,
            "dataset_date": "live",
            "reason": None,
        }
        cache.set(key, "osm_roads", DATASET_VERSION, payload, "found", config.ttl_osm_sec)
        cache.record_source_health("osm_roads", "ok", dataset_date="live")
        return payload
    except Exception as exc:
        logger.warning("Overpass roads failed for (%s, %s): %s; trying OSRM/Photon OSM fallback.", lat, lon, exc)
        fb = _fallback_roads_photon_osrm(lat, lon, config)
        if fb.get("status") == "found":
            cache.set(key, "osm_roads", DATASET_VERSION, fb, "found", config.ttl_osm_sec)
            cache.record_source_health("osm_roads", "ok", dataset_date="live")
            return fb

        cache.record_source_health("osm_roads", "error", error=str(exc))
        payload = {
            "status": "unknown",
            "reason": f"Overpass API error: {exc}",
            "source": SOURCE_NAME,
            "dataset_date": "live",
        }
        cache.set(key, "osm_roads", DATASET_VERSION, payload, "unknown", config.ttl_failure_sec)
        return payload


def collect_osm_roads(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Return highway and access road FeatureRecords."""
    res = _fetch_osm_roads(lat, lon, config, cache)
    src = res.get("source", SOURCE_NAME)
    ds_date = res.get("dataset_date", "live")

    if res.get("status") != "found":
        reason = res.get("reason") or "OSM road data unavailable"
        return {
            "dist_nearest_nh_km": make_unknown_feature("dist_nearest_nh_km", src, reason, ds_date, "km"),
            "dist_nearest_sh_km": make_unknown_feature("dist_nearest_sh_km", src, reason, ds_date, "km"),
            "dist_nearest_major_road_km": make_unknown_feature("dist_nearest_major_road_km", src, reason, ds_date, "km"),
            "access_road_type": make_unknown_feature("access_road_type", src, reason, ds_date),
        }

    out: dict[str, FeatureRecord] = {}
    if res.get("dist_nearest_nh_km") is not None:
        out["dist_nearest_nh_km"] = make_feature("dist_nearest_nh_km", res["dist_nearest_nh_km"], src, ds_date, "km", res.get("nh_ref"))
    else:
        out["dist_nearest_nh_km"] = make_unknown_feature(
            "dist_nearest_nh_km", src, "not found in map data within 15 km", ds_date, "km", "not_found_in_map_data"
        )

    if res.get("dist_nearest_sh_km") is not None:
        out["dist_nearest_sh_km"] = make_feature("dist_nearest_sh_km", res["dist_nearest_sh_km"], src, ds_date, "km", res.get("sh_ref"))
    else:
        out["dist_nearest_sh_km"] = make_unknown_feature(
            "dist_nearest_sh_km", src, "not found in map data within 15 km", ds_date, "km", "not_found_in_map_data"
        )

    if res.get("dist_nearest_major_road_km") is not None:
        out["dist_nearest_major_road_km"] = make_feature(
            "dist_nearest_major_road_km", res["dist_nearest_major_road_km"], src, ds_date, "km", res.get("major_detail")
        )
    else:
        out["dist_nearest_major_road_km"] = make_unknown_feature(
            "dist_nearest_major_road_km", src, "not found in map data within 15 km", ds_date, "km", "not_found_in_map_data"
        )

    if res.get("access_road_type") is not None:
        out["access_road_type"] = make_feature("access_road_type", res["access_road_type"], src, ds_date, None, "Within 250 m")
    else:
        out["access_road_type"] = make_unknown_feature(
            "access_road_type", src, "not found in map data within 250 m", ds_date, None, "not_found_in_map_data"
        )

    return out
