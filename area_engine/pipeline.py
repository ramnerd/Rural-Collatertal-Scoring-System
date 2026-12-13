"""Main Area Intelligence Engine pipeline orchestrator."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal, Optional

from area_engine.collectors.census import collect_census
from area_engine.collectors.coast_cyclone import collect_coast_cyclone
from area_engine.collectors.dem_terrain import collect_dem_terrain
from area_engine.collectors.groundwater import collect_groundwater
from area_engine.collectors.landuse import collect_landuse
from area_engine.collectors.osm_amenities import collect_osm_amenities
from area_engine.collectors.osm_roads import collect_osm_roads
from area_engine.collectors.routing import collect_routing
from area_engine.collectors.seismic import collect_seismic
from area_engine.collectors.sentinel2 import collect_sentinel2
from area_engine.collectors.surface_water import collect_surface_water
from area_engine.collectors.viirs import collect_viirs
from area_engine.collectors.worldcover import collect_worldcover
from area_engine.collectors.worldpop_ghsl import collect_river_flood_rp100, collect_worldpop
from area_engine.config import EngineConfig, get_config
from area_engine.gate.lgd_lookup import run_location_gate
from area_engine.report.builder import build_report_lists
from area_engine.scoring.engine import score_features
from area_engine.store.cache import CacheStore, make_report_id
from area_engine.store.feature_schema import AreaReport, FeatureRecord
from area_engine.store.provenance import STANDARD_ATTRIBUTIONS, utc_now_iso


def evaluate_location(
    lat: float,
    lon: float,
    profile: Literal["town", "peri_urban", "village"] = "town",
    stated_state: Optional[str] = None,
    stated_district: Optional[str] = None,
    valuer_land_use_zone: Optional[str] = None,
    valuer_land_use_source: Optional[str] = None,
    valuer_land_use_date: Optional[str] = None,
    config: Optional[EngineConfig] = None,
    cache: Optional[CacheStore] = None,
) -> AreaReport:
    """Evaluate a geographic point in India through all 5 stages of the Area Intelligence Engine."""
    cfg = config or get_config()
    store = cache or CacheStore(cfg.cache_db)

    lat_r = round(float(lat), 5)
    lon_r = round(float(lon), 5)
    report_id = make_report_id(lat_r, lon_r, profile, cfg.rules_version, cfg.engine_version)

    # Stage 1: Location Gate
    gate = run_location_gate(
        lat_r,
        lon_r,
        cfg,
        store,
        stated_state=stated_state,
        stated_district=stated_district,
    )

    if not gate.passed:
        rejected_report = AreaReport(
            report_id=report_id,
            lat=lat_r,
            lon=lon_r,
            profile=profile,
            created_at=utc_now_iso(),
            engine_version=cfg.engine_version,
            rules_version=cfg.rules_version,
            gate=gate,
            features={c.feature: c for c in gate.checks},
            sub_scores={},
            overall_score=None,
            confidence_score=0.0,
            confidence_label="rejected",
            routing_recommendation="STOP: Location failed gate check. Do not proceed.",
            pros=[],
            cons=[f"Location Gate rejected: {gate.rejection_reason}"],
            unknowns=[],
            checks=[],
            attributions=[STANDARD_ATTRIBUTIONS["lgd"], STANDARD_ATTRIBUTIONS["osm"]],
        )
        store.save_report(rejected_report)
        return rejected_report

    # Stage 2: Parallel Independent Data Collectors
    features: dict[str, FeatureRecord] = {}
    tasks = {
        "osm_roads": lambda: collect_osm_roads(lat_r, lon_r, cfg, store),
        "osm_amenities": lambda: collect_osm_amenities(lat_r, lon_r, cfg, store),
        "routing": lambda: collect_routing(lat_r, lon_r, cfg, store),
        "worldcover": lambda: collect_worldcover(lat_r, lon_r, cfg, store),
        "sentinel2": lambda: collect_sentinel2(lat_r, lon_r, cfg, store),
        "dem_terrain": lambda: collect_dem_terrain(lat_r, lon_r, cfg, store),
        "surface_water": lambda: collect_surface_water(lat_r, lon_r, cfg, store),
        "viirs": lambda: collect_viirs(lat_r, lon_r, cfg, store),
        "seismic": lambda: collect_seismic(gate.state, gate.district, cfg, store),
        "coast_cyclone": lambda: collect_coast_cyclone(lat_r, lon_r, gate.state, gate.district, cfg, store),
        "census": lambda: collect_census(gate.state, gate.district, cfg, store),
        "groundwater": lambda: collect_groundwater(gate.state, gate.district, cfg, store),
        "landuse": lambda: collect_landuse(valuer_land_use_zone, valuer_land_use_source, valuer_land_use_date),
        "worldpop": lambda: collect_worldpop(lat_r, lon_r, cfg, store),
        "river_flood": lambda: collect_river_flood_rp100(lat_r, lon_r, cfg, store),
    }
    if os.getenv("AREA_ENGINE_MAP_PROVIDER") == "free_non_osm":
        from area_engine.free_maps_adapter import collect_free_maps_features

        for name in ("osm_roads", "osm_amenities", "worldpop", "viirs"):
            tasks.pop(name, None)
        tasks["free_maps"] = lambda: collect_free_maps_features(lat_r, lon_r, cfg, store)

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fn): name for name, fn in tasks.items()}
        for fut in as_completed(futures):
            try:
                res = fut.result()
                features.update(res)
            except Exception:
                # Collectors handle their own exceptions internally; this is a final safety net
                pass

    # Stage 4: YAML Scoring Rules
    sub_scores, overall_score, conf_score, conf_label, routing_rec, check_results = score_features(
        features, profile=profile
    )

    if gate.stated_mismatch:
        routing_rec = f"FLAGGED ({gate.mismatch_detail}) - {routing_rec}"

    # Stage 5: Area Report
    pros, cons, unknowns = build_report_lists(check_results)
    if gate.stated_mismatch and gate.mismatch_detail:
        cons.insert(0, f"Administrative mismatch: {gate.mismatch_detail}")
    if gate.border_area_flag:
        cons.append("Border proximity flag: Location is within 25 km of an international boundary.")

    report = AreaReport(
        report_id=report_id,
        lat=lat_r,
        lon=lon_r,
        profile=profile,
        created_at=utc_now_iso(),
        engine_version=cfg.engine_version,
        rules_version=cfg.rules_version,
        gate=gate,
        features=features,
        sub_scores=sub_scores,
        overall_score=overall_score,
        confidence_score=conf_score,
        confidence_label=conf_label,  # type: ignore[arg-type]
        routing_recommendation=routing_rec,
        pros=pros,
        cons=cons,
        unknowns=unknowns,
        checks=check_results,
        attributions=list(STANDARD_ATTRIBUTIONS.values()),
    )
    store.save_report(report)
    return report
