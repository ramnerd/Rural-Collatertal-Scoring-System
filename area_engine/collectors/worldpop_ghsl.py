"""WorldPop 1 km gridded population density & JRC Global River Flood Hazard 2.1.2 collectors."""

from __future__ import annotations

import logging
import math
from typing import Any

import pyproj
import rasterio
import requests
from shapely.geometry import Point, shape

from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore, make_cache_key
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature

logger = logging.getLogger(__name__)

WORLDPOP_URL = "https://api.worldpop.org/v3/population"
WORLDPOP_SOURCE = "WorldPop Global2 (100 m constrained population estimates)"
WORLDPOP_YEAR = 2020

FLOOD_BASE_URL = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/flood_hazard/"
FLOOD_SOURCE = "Copernicus EMS / JRC Global River Flood Hazard 2.1.2"


def _geodesic_circle(lat: float, lon: float, radius_m: float) -> list[list[float]]:
    geod = pyproj.Geod(ellps="WGS84")
    ring = [list(geod.fwd(lon, lat, heading, radius_m)[:2]) for heading in range(0, 360, 10)]
    ring.append(ring[0])
    return ring


def collect_worldpop(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Fetch real 1 km gridded population and density (people/km2) from WorldPop v3 API."""
    key = make_cache_key(lat, lon, "worldpop", f"v3-{WORLDPOP_YEAR}")
    cached = cache.get(key)

    if cached is None:
        try:
            ring = _geodesic_circle(lat, lon, 1000.0)
            resp = requests.post(
                WORLDPOP_URL,
                json={"geojson": {"type": "Polygon", "coordinates": [ring]}, "year": WORLDPOP_YEAR},
                headers={"User-Agent": config.user_agent},
                timeout=min(config.http_timeout_sec, 20.0),
            )
            resp.raise_for_status()
            data = resp.json().get("data", resp.json())
            total_pop = float(data["total_population"])
            density = float(data["population_density"])
            area_km2 = float(data["area_km2"])
            if area_km2 <= 0 or total_pop < 0:
                raise ValueError("WorldPop returned invalid area or negative population.")

            cached = {
                "status": "found",
                "worldpop_pop_1km": round(total_pop, 0),
                "worldpop_density_1km": round(density, 1),
                "dataset_date": str(data.get("data_year", WORLDPOP_YEAR)),
                "source": data.get("data_source") or WORLDPOP_SOURCE,
                "reason": None,
            }
            cache.set(key, "worldpop", f"v3-{WORLDPOP_YEAR}", cached, "found", config.ttl_worldcover_sec)
            cache.record_source_health("worldpop", "ok", dataset_date=cached["dataset_date"])
        except Exception as exc:
            logger.warning("WorldPop fetch failed for (%s, %s): %s", lat, lon, exc)
            cache.record_source_health("worldpop", "error", error=str(exc))
            cached = {
                "status": "unknown",
                "reason": f"WorldPop API error: {exc}",
                "source": WORLDPOP_SOURCE,
                "dataset_date": str(WORLDPOP_YEAR),
            }
            cache.set(key, "worldpop", f"v3-{WORLDPOP_YEAR}", cached, "unknown", config.ttl_failure_sec)

    src = cached.get("source", WORLDPOP_SOURCE)
    ds_date = cached.get("dataset_date", str(WORLDPOP_YEAR))
    if cached.get("status") != "found":
        reason = cached.get("reason") or "WorldPop unavailable"
        return {
            "worldpop_density_1km": make_unknown_feature("worldpop_density_1km", src, reason, ds_date, "people/km2"),
            "worldpop_pop_1km": make_unknown_feature("worldpop_pop_1km", src, reason, ds_date, "people"),
        }

    return {
        "worldpop_density_1km": make_feature(
            "worldpop_density_1km", cached["worldpop_density_1km"], src, ds_date, "people/km2", "1 km geodesic circle", 100.0
        ),
        "worldpop_pop_1km": make_feature(
            "worldpop_pop_1km", cached["worldpop_pop_1km"], src, ds_date, "people", "1 km geodesic circle", 100.0
        ),
    }


def collect_river_flood_rp100(lat: float, lon: float, config: EngineConfig, cache: CacheStore) -> dict[str, FeatureRecord]:
    """Fetch JRC Global River Flood Hazard 2.1.2 (100-year return period depth in meters)."""
    key = make_cache_key(lat, lon, "jrc_river_flood", "v2.1.2-rp100")
    cached = cache.get(key)

    if cached is None:
        try:
            idx_resp = requests.get(
                f"{FLOOD_BASE_URL}tile_extents.geojson",
                headers={"User-Agent": config.user_agent},
                timeout=15.0,
            )
            idx_resp.raise_for_status()
            features = idx_resp.json().get("features", [])
            pt = Point(lon, lat)
            hits = [f["properties"] for f in features if shape(f["geometry"]).covers(pt)]
            if len(hits) != 1:
                raise ValueError("Coordinate not uniquely covered by JRC flood tile index.")
            tile = hits[0]
            cog_url = f"{FLOOD_BASE_URL}RP100/ID{tile['id']}_{tile['name']}_RP100_depth.tif"

            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_TIMEOUT="12"):
                with rasterio.open(cog_url) as src_ds:
                    vals = list(src_ds.sample([(lon, lat)]))
                    val = float(vals[0][0]) if vals else None
                    if val is None or (src_ds.nodata is not None and val == float(src_ds.nodata)) or not math.isfinite(val) or val < 0:
                        # Masked outside riverine flood extent -> 0.0m river flood depth or masked
                        val = 0.0

            cached = {
                "status": "found",
                "depth_m": round(val, 2),
                "source": FLOOD_SOURCE,
                "dataset_date": "2026-01-12",
                "reason": None,
            }
            cache.set(key, "jrc_river_flood", "v2.1.2-rp100", cached, "found", config.ttl_surface_water_sec)
            cache.record_source_health("jrc_river_flood", "ok", dataset_date="2026-01-12")
        except Exception as exc:
            logger.warning("JRC River Flood RP100 failed for (%s, %s): %s", lat, lon, exc)
            cache.record_source_health("jrc_river_flood", "error", error=str(exc))
            cached = {
                "status": "unknown",
                "reason": f"JRC River Flood error: {exc}",
                "source": FLOOD_SOURCE,
                "dataset_date": "2026-01-12",
            }
            cache.set(key, "jrc_river_flood", "v2.1.2-rp100", cached, "unknown", config.ttl_failure_sec)

    src = cached.get("source", FLOOD_SOURCE)
    ds_date = cached.get("dataset_date", "2026-01-12")
    if cached.get("status") != "found":
        return {
            "river_flood_depth_rp100_m": make_unknown_feature(
                "river_flood_depth_rp100_m", src, cached.get("reason") or "JRC River Flood unavailable", ds_date, "m"
            )
        }

    return {
        "river_flood_depth_rp100_m": make_feature(
            "river_flood_depth_rp100_m",
            cached["depth_m"],
            src,
            ds_date,
            "m",
            "100-year return period river inundation depth",
            90.0,
        )
    }
