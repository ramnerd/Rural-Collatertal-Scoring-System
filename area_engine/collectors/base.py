"""Shared geospatial, HTTP, Overpass, and COG raster window utilities for collectors."""

from __future__ import annotations

import logging
import math
import threading
from typing import Any, Optional

import numpy as np
import pyproj
import rasterio
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from area_engine.config import EngineConfig

logger = logging.getLogger(__name__)

_OVERPASS_LOCK = threading.Lock()
OVERPASS_MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]


def utm_epsg_for_point(lat: float, lon: float) -> int:
    """Return the WGS84 UTM North EPSG code for an Indian coordinate."""
    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    return (32600 + zone) if lat >= 0 else (32700 + zone)


def make_metric_transformer(lat: float, lon: float) -> pyproj.Transformer:
    """Create a WGS84 (lon, lat) -> local UTM metric transformer."""
    epsg = utm_epsg_for_point(lat, lon)
    return pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km between two WGS84 points."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(a))


def post_overpass(query: str, config: EngineConfig) -> dict[str, Any]:
    """Execute an Overpass QL query with multi-mirror failover and serialization."""
    endpoints = [config.overpass_url] + [m for m in OVERPASS_MIRRORS if m != config.overpass_url]
    # Prefer fast mirrors first when using the default public overpass-api.de
    if config.overpass_url == "https://overpass-api.de/api/interpreter":
        endpoints = OVERPASS_MIRRORS

    last_exc: Exception | None = None
    with _OVERPASS_LOCK:
        for url in endpoints:
            try:
                resp = requests.post(
                    url,
                    data={"data": query},
                    headers={"User-Agent": config.user_agent},
                    timeout=min(config.http_timeout_sec, 8.0),
                )
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                logger.warning("Overpass mirror %s failed: %s", url, exc)
                last_exc = exc
                continue

    assert last_exc is not None
    raise last_exc


def read_cog_window(
    href: str,
    lat: float,
    lon: float,
    radius_m: float,
) -> tuple[np.ndarray, float, Optional[float]]:
    """Read a square metric window around (lat, lon) from a Cloud-Optimized GeoTIFF.

    Returns (2D numpy array, pixel_size_m, nodata_value).
    """
    # Convert radius_m to approximate degrees for bounding box in EPSG:4326
    dlat = radius_m / 111320.0
    dlon = radius_m / (111320.0 * max(0.1, math.cos(math.radians(lat))))
    west, south, east, north = lon - dlon, lat - dlat, lon + dlon, lat + dlat

    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff"):
        with rasterio.open(href) as src:
            minx, miny, maxx, maxy = transform_bounds("EPSG:4326", src.crs, west, south, east, north)
            win = from_bounds(minx, miny, maxx, maxy, src.transform)
            data = src.read(1, window=win, boundless=True, fill_value=src.nodata if src.nodata is not None else 0)
            res_x = abs(src.res[0])
            # If CRS is geographic degrees, convert approx to meters
            if src.crs and src.crs.is_geographic:
                res_m = res_x * 111320.0
            else:
                res_m = res_x
            return data, float(res_m), src.nodata


def read_cog_point(href: str, lat: float, lon: float) -> Optional[float]:
    """Read the exact pixel value at (lat, lon) from a Cloud-Optimized GeoTIFF."""
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff"):
        with rasterio.open(href) as src:
            transformer = pyproj.Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            x, y = transformer.transform(lon, lat)
            vals = list(src.sample([(x, y)]))
            if not vals:
                return None
            val = float(vals[0][0])
            if src.nodata is not None and val == float(src.nodata):
                return None
            return val
