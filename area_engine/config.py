"""Centralized configuration for the Vastu Area Intelligence Engine."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

# Project root is parent of area_engine/
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class EngineConfig:
    """Immutable runtime configuration loaded from environment variables."""

    project_root: Path = PROJECT_ROOT
    data_dir: Path = Path(os.getenv("AREA_ENGINE_DATA_DIR", str(PROJECT_ROOT / "data")))
    cache_db: Path = Path(os.getenv("AREA_ENGINE_CACHE_DB", str(PROJECT_ROOT / "data" / "cache.sqlite")))

    # External endpoints
    osrm_base_url: str = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip("/")
    overpass_url: str = os.getenv("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
    nominatim_url: str = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org").rstrip("/")
    planetary_computer_stac_url: str = os.getenv(
        "PLANETARY_COMPUTER_STAC_URL", "https://planetarycomputer.microsoft.com/api/stac/v1"
    )
    earth_search_stac_url: str = os.getenv(
        "EARTH_SEARCH_STAC_URL", "https://earth-search.aws.element84.com/v1"
    )

    # Optional credentials
    nasa_earthdata_token: str = os.getenv("NASA_EARTHDATA_TOKEN", "").strip()

    # HTTP & operational settings
    http_timeout_sec: float = float(os.getenv("AREA_ENGINE_HTTP_TIMEOUT", "25.0"))
    user_agent: str = "VastuAreaIntelligenceEngine/1.0 (https://github.com/vastu-area-engine; contact=engineering@vastu.local)"

    # Cache TTLs in seconds
    ttl_sentinel2_sec: int = 90 * 86400        # 90 days
    ttl_worldcover_sec: int = 365 * 86400      # 1 year
    ttl_dem_sec: int = 365 * 86400             # Static
    ttl_surface_water_sec: int = 365 * 86400   # Per release
    ttl_viirs_sec: int = 365 * 86400           # Yearly
    ttl_osm_sec: int = 30 * 86400              # Monthly
    ttl_osrm_sec: int = 30 * 86400             # With OSM refresh
    ttl_nominatim_sec: int = 90 * 86400        # 90 days
    ttl_failure_sec: int = 300                 # 5 minutes for transient failures

    # Engine versions
    engine_version: str = "area-engine 1.0"
    rules_version: str = "scoring 1.0"


def get_config() -> EngineConfig:
    """Return a fresh EngineConfig instance."""
    data_dir = Path(os.getenv("AREA_ENGINE_DATA_DIR", str(PROJECT_ROOT / "data")))
    if not data_dir.is_absolute():
        data_dir = PROJECT_ROOT / data_dir
    cache_db = Path(os.getenv("AREA_ENGINE_CACHE_DB", str(data_dir / "cache.sqlite")))
    if not cache_db.is_absolute():
        cache_db = PROJECT_ROOT / cache_db
    return EngineConfig(
        project_root=PROJECT_ROOT,
        data_dir=data_dir,
        cache_db=cache_db,
        nasa_earthdata_token=os.getenv("NASA_EARTHDATA_TOKEN", "").strip(),
    )
