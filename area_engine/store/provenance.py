"""Provenance helpers and required open-data attributions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from area_engine import ENGINE_VERSION, RULES_VERSION
from area_engine.store.feature_schema import FeatureRecord, FeatureStatus


STANDARD_ATTRIBUTIONS: dict[str, str] = {
    "osm": "Map data © OpenStreetMap contributors (ODbL).",
    "osrm": "Routing powered by OSRM using OpenStreetMap data (ODbL).",
    "worldcover": "Land cover: ESA WorldCover 10 m (© ESA WorldCover project / Copernicus Sentinel data).",
    "sentinel2": "Optical imagery: Copernicus Sentinel-2 L2A (ESA / Earth Search AWS).",
    "copernicus_dem": "Elevation: Copernicus DEM GLO-30 (© DLR e.V. / Airbus / ESA).",
    "jrc_gsw": "Surface water: EC JRC / Google Global Surface Water.",
    "viirs": "Night-time lights: NASA Black Marble VIIRS (NASA LAADS DAAC).",
    "bis": "Seismic zones: Bureau of Indian Standards IS 1893 (Part 1).",
    "imd": "Cyclone hazard: India Meteorological Department (IMD) / NDMA.",
    "census": "Demographics: Census of India (Office of the Registrar General & Census Commissioner).",
    "cgwb": "Groundwater: Central Ground Water Board (CGWB) Dynamic Ground Water Resources.",
    "lgd": "Administrative units: Local Government Directory (lgdirectory.gov.in) & Survey of India consistent boundaries.",
    "overture": "Places and buildings: Overture Maps Foundation, excluding OpenStreetMap-derived provenance.",
    "morth": "National highways: MoRTH / PM GatiShakti India Geodata.",
    "nic": "Road, rail and subdistrict map features: National Informatics Centre / NIC Street.",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_feature(
    feature: str,
    value: Any,
    source: str,
    dataset_date: Optional[str],
    unit: Optional[str] = None,
    detail: Optional[str] = None,
    resolution_m: Optional[float] = None,
    status: FeatureStatus = "found",
    reason: Optional[str] = None,
    fetched_at: Optional[str] = None,
) -> FeatureRecord:
    """Create a FeatureRecord with full provenance metadata."""
    return FeatureRecord(
        feature=feature,
        value=value,
        unit=unit,
        detail=detail,
        source=source,
        dataset_date=dataset_date,
        fetched_at=fetched_at or utc_now_iso(),
        resolution_m=resolution_m,
        status=status,
        reason=reason,
        engine_version=ENGINE_VERSION,
        rules_version=RULES_VERSION,
    )


def make_unknown_feature(
    feature: str,
    source: str,
    reason: str,
    dataset_date: Optional[str] = None,
    unit: Optional[str] = None,
    status: FeatureStatus = "unknown",
) -> FeatureRecord:
    """Create an explicit unknown/not-found FeatureRecord when a source fails or has no data."""
    return make_feature(
        feature=feature,
        value=None,
        unit=unit,
        detail=None,
        source=source,
        dataset_date=dataset_date,
        resolution_m=None,
        status=status,
        reason=reason,
    )
