"""India boundary point-in-polygon, border proximity, and reverse-geocoding."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import pyproj
import requests
from shapely.geometry import Point, shape
from shapely.ops import transform
from shapely.prepared import prep
from tenacity import retry, stop_after_attempt, wait_exponential

from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key

logger = logging.getLogger(__name__)

# India's approximate bounding box (lat 6.4..37.2, lon 68.1..97.5)
INDIA_BBOX = (6.4, 68.1, 37.2, 97.5)


@lru_cache(maxsize=4)
def _load_india_geometry(boundary_path_str: str):
    path = Path(boundary_path_str)
    if not path.exists():
        return None, None
    data = json.loads(path.read_text(encoding="utf-8"))
    features = data.get("features", [])
    if not features:
        return None, None
    geom = shape(features[0]["geometry"])
    return geom, prep(geom)


def check_india_polygon(lat: float, lon: float, config: EngineConfig) -> dict[str, Any]:
    """Check if (lat, lon) lies inside the India land boundary polygon and compute border proximity."""
    if not (INDIA_BBOX[0] <= lat <= INDIA_BBOX[2] and INDIA_BBOX[1] <= lon <= INDIA_BBOX[3]):
        return {
            "in_india_bbox": False,
            "in_india_polygon": False,
            "border_area_flag": False,
            "source": "India bounding box & Natural Earth 1:50m India boundary",
            "dataset_date": "2024-01-01",
        }

    boundary_path = config.data_dir / "india_boundary.geojson"
    geom, prepared = _load_india_geometry(str(boundary_path))
    if geom is None or prepared is None:
        return {
            "in_india_bbox": True,
            "in_india_polygon": None,
            "border_area_flag": False,
            "source": "India bounding box (local boundary GeoJSON missing)",
            "dataset_date": "2024-01-01",
        }

    pt = Point(lon, lat)
    inside = bool(prepared.contains(pt) or prepared.touches(pt))

    border_flag = False
    if inside:
        # Approximate metric distance to boundary using local azimuthal equidistant projection
        aeqd = pyproj.CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m")
        project = pyproj.Transformer.from_crs("EPSG:4326", aeqd, always_xy=True).transform
        local_boundary = transform(project, geom.boundary)
        dist_km = local_boundary.distance(Point(0.0, 0.0)) / 1000.0
        if dist_km <= 25.0:
            # Exclude coastline so coastal towns are not flagged as international land borders
            coast_path = config.data_dir / "india_coastline.geojson"
            is_coastal_edge = False
            if coast_path.exists():
                coast_data = json.loads(coast_path.read_text(encoding="utf-8"))
                coast_geoms = [shape(f["geometry"]) for f in coast_data.get("features", []) if f.get("geometry")]
                if coast_geoms:
                    coast_dist_km = min(transform(project, g).distance(Point(0.0, 0.0)) for g in coast_geoms) / 1000.0
                    is_coastal_edge = coast_dist_km <= 25.0
            border_flag = not is_coastal_edge

    return {
        "in_india_bbox": True,
        "in_india_polygon": inside,
        "border_area_flag": border_flag,
        "source": "Natural Earth 1:50m India boundary (data/india_boundary.geojson)",
        "dataset_date": "2024-01-01",
    }


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=1, max=4), reraise=True)
def _nominatim_reverse(lat: float, lon: float, config: EngineConfig) -> dict[str, Any]:
    resp = requests.get(
        f"{config.nominatim_url}/reverse",
        params={"lat": lat, "lon": lon, "format": "jsonv2", "addressdetails": 1, "zoom": 14},
        headers={"User-Agent": config.user_agent},
        timeout=config.http_timeout_sec,
    )
    resp.raise_for_status()
    return resp.json()


def reverse_geocode_admin(
    lat: float,
    lon: float,
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, Any]:
    """Fetch administrative unit (country, state, district, village/town) from Nominatim with SQLite cache."""
    key = make_cache_key(lat, lon, "nominatim_reverse", "v1")
    cached = cache.get(key)
    if cached is not None:
        return cached

    try:
        data = _nominatim_reverse(lat, lon, config)
        addr = data.get("address", {}) if isinstance(data, dict) else {}
        country_code = (addr.get("country_code") or "").lower()
        state = addr.get("state") or addr.get("region")
        district = addr.get("state_district") or addr.get("county") or addr.get("district")
        sub_district = addr.get("subdistrict") or addr.get("town") or addr.get("city")
        village_or_town = (
            addr.get("village")
            or addr.get("town")
            or addr.get("city")
            or addr.get("suburb")
            or addr.get("hamlet")
        )
        # Nominatim returns {"error": "Unable to geocode"} for open ocean
        has_error = "error" in data
        payload = {
            "status": "found" if (not has_error and country_code) else "not_found_in_map_data",
            "country_code": country_code or None,
            "country": addr.get("country"),
            "state": state,
            "district": district,
            "sub_district": sub_district,
            "village_or_town": village_or_town,
            "source": "OpenStreetMap Nominatim Reverse Geocode",
            "dataset_date": "live",
            "reason": data.get("error") if has_error else None,
        }
        cache.set(key, "nominatim_reverse", "v1", payload, payload["status"], config.ttl_nominatim_sec)
        cache.record_source_health("nominatim", "ok", dataset_date="live")
        return payload
    except Exception as exc:
        logger.warning("Nominatim reverse geocode failed for (%s, %s): %s", lat, lon, exc)
        cache.record_source_health("nominatim", "error", error=str(exc))
        payload = {
            "status": "unknown",
            "country_code": None,
            "country": None,
            "state": None,
            "district": None,
            "sub_district": None,
            "village_or_town": None,
            "source": "OpenStreetMap Nominatim Reverse Geocode",
            "dataset_date": "live",
            "reason": f"Nominatim lookup failed: {exc}",
        }
        cache.set(key, "nominatim_reverse", "v1", payload, "unknown", config.ttl_failure_sec)
        return payload
