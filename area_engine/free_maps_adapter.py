"""Adapter that integrates the free-map standalone engine into the main Vastu pipeline."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

from area_engine.config import EngineConfig
from area_engine.store.cache import CacheStore
from area_engine.store.feature_schema import FeatureRecord
from area_engine.store.provenance import make_feature, make_unknown_feature


def _load_free_maps_core() -> Any:
    package_name = "_vastu_free_maps_area_engine"
    source = Path(__file__).resolve().parent.parent / "Area_Intelligence_Engine_Free_Maps" / "source" / "area_engine"
    if package_name not in sys.modules:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            package_name,
            source / "__init__.py",
            submodule_search_locations=[str(source)],
        )
        if spec is None or spec.loader is None:
            raise RuntimeError("Could not load the free-map engine package")
        package = importlib.util.module_from_spec(spec)
        sys.modules[package_name] = package
        spec.loader.exec_module(package)
    return importlib.import_module(f"{package_name}.core")


def _distance_feature(
    feature_name: str,
    factor: dict[str, Any],
    unit: str = "km",
) -> FeatureRecord:
    source = factor.get("source") or "Free map providers"
    dataset_date = factor.get("dataset_date")
    if factor.get("status") == "measured" and isinstance(factor.get("value"), (int, float)):
        nearest = factor.get("nearest") or {}
        detail = nearest.get("ref") or nearest.get("name")
        return make_feature(feature_name, factor["value"], source, str(dataset_date) if dataset_date else None,
                            unit, detail)
    reason = factor.get("reason") or "No verified free-map measurement"
    return make_unknown_feature(feature_name, source, reason, str(dataset_date) if dataset_date else None, unit)


def collect_free_maps_features(
    lat: float,
    lon: float,
    config: EngineConfig,
    cache: CacheStore,
) -> dict[str, FeatureRecord]:
    """Convert one free-map evaluation into the main pipeline FeatureRecord schema."""
    core = _load_free_maps_core()
    result = core.evaluate(lat, lon, scoring_only=True)
    factors = result.get("factors") or {}
    out: dict[str, FeatureRecord] = {}

    road_mapping = {
        "nearest_nh": "dist_nearest_nh_km",
        "nearest_sh": "dist_nearest_sh_km",
        "nearest_major_road": "dist_nearest_major_road_km",
        "railway_station": "dist_railway_station_km",
        "bus_station": "dist_bus_stand_km",
    }
    for source_name, feature_name in road_mapping.items():
        out[feature_name] = _distance_feature(feature_name, factors.get(source_name, {}))

    amenity_mapping = {
        "school": "dist_school_km",
        "hospital": "dist_hospital_km",
        "bank": "dist_bank_atm_km",
        "market": "dist_market_km",
        "police": "dist_police_km",
        "post_office": "dist_post_office_km",
        "nuisance": "dist_nuisance_km",
    }
    for source_name, feature_name in amenity_mapping.items():
        out[feature_name] = _distance_feature(feature_name, factors.get(source_name, {}))

    development = result.get("development") or {}
    population = development.get("population") or {}
    population_1km = population.get("areas", {}).get("1")
    population_5km = population.get("areas", {}).get("5")
    pop_source = population.get("source") or "WorldPop Global2"
    pop_date = population.get("dataset_date")
    if population_1km and (population_1km.get("provider_aggregate") or population_1km.get("coverage", 0) >= .95):
        out["worldpop_density_1km"] = make_feature(
            "worldpop_density_1km", population_1km["density_people_km2"], pop_source,
            str(pop_date) if pop_date else None, "people/km2",
            "1 km geodesic provider polygon", 1000.0,
        )
        out["worldpop_pop_1km"] = make_feature(
            "worldpop_pop_1km", population_1km["value"], pop_source,
            str(pop_date) if pop_date else None, "people",
            "1 km geodesic provider polygon", 1000.0,
        )
    else:
        reason = population.get("reason") or "WorldPop 1 km measurement unavailable"
        out["worldpop_density_1km"] = make_unknown_feature(
            "worldpop_density_1km", pop_source, reason, str(pop_date) if pop_date else None, "people/km2"
        )
        out["worldpop_pop_1km"] = make_unknown_feature(
            "worldpop_pop_1km", pop_source, reason, str(pop_date) if pop_date else None, "people"
        )

    if population_5km:
        out["worldpop_pop_5km"] = make_feature(
            "worldpop_pop_5km", population_5km["value"], pop_source,
            str(pop_date) if pop_date else None, "people",
            "5 km geodesic provider polygon", 5000.0,
        )

    lights = result.get("night_lights") or {}
    annual = lights.get("annual") or []
    mean_500 = annual[-1].get("500", {}).get("mean") if annual else None
    light_source = lights.get("source") or "NASA VIIRS VNP46A4"
    light_date = lights.get("dataset_date")
    change = factors.get("night_light_change") or {}
    if isinstance(mean_500, (int, float)):
        out["viirs_radiance_500m"] = make_feature(
            "viirs_radiance_500m", mean_500, light_source,
            str(light_date) if light_date else None, "nW/cm2/sr",
            "500 m annual mean", 500.0,
        )
    else:
        out["viirs_radiance_500m"] = make_unknown_feature(
            "viirs_radiance_500m", light_source,
            lights.get("reason") or "NASA Black Marble annual radiance unavailable",
            str(light_date) if light_date else None, "nW/cm2/sr",
        )
    if change.get("status") == "measured" and isinstance(change.get("value"), (int, float)):
        out["viirs_trend_3yr_pct"] = make_feature(
            "viirs_trend_3yr_pct", change["value"], light_source,
            str(change.get("dataset_date") or light_date or ""), "%",
            "Five-year annual mean radiance change", 1000.0,
        )
    else:
        out["viirs_trend_3yr_pct"] = make_unknown_feature(
            "viirs_trend_3yr_pct", light_source,
            change.get("reason") or "NASA Black Marble trend unavailable",
            str(change.get("dataset_date") or light_date) if (change.get("dataset_date") or light_date) else None,
            "%",
        )

    cache.record_source_health("free_maps", "ok" if result.get("status") == "VALID_LAND" else "degraded",
                               dataset_date=result.get("night_lights", {}).get("dataset_date"))
    return out
