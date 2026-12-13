"""Scoring engine, report builder, PDF export, and Geo-JEPA readiness tests."""

from __future__ import annotations

import torch

from area_engine.models.geo_jepa import (
    GeoJEPAAreaEncoder,
    get_valuation_readiness,
    report_to_feature_vector,
)
from area_engine.report.builder import build_report_lists
from area_engine.report.pdf_export import export_report_pdf
from area_engine.scoring.engine import score_features
from area_engine.store.feature_schema import AreaReport, GateResult
from area_engine.store.provenance import make_feature, make_unknown_feature


def test_scoring_profiles_and_pdf_export(tmp_path):
    features = {
        "dist_nearest_nh_km": make_feature("dist_nearest_nh_km", 1.37, "OpenStreetMap", "2026-11-01", "km", "NH-16"),
        "dist_nearest_major_road_km": make_feature("dist_nearest_major_road_km", 0.5, "OpenStreetMap", "2026-11-01", "km", "SH-37"),
        "drive_time_town_min": make_feature("drive_time_town_min", 22.0, "OSRM", "live", "min", "Srikakulam"),
        "dist_school_km": make_feature("dist_school_km", 1.2, "OpenStreetMap", "2026-11-01", "km", "ZPHS"),
        "dist_hospital_km": make_unknown_feature("dist_hospital_km", "OpenStreetMap", "not found in map data within 15 km", "2026-11-01", "km", "not_found_in_map_data"),
        "worldcover_builtup_pct": make_feature("worldcover_builtup_pct", 18.5, "ESA WorldCover", "2021-01-01", "%"),
        "seismic_zone": make_feature("seismic_zone", "II", "BIS IS 1893", "2016-01-01", "zone"),
        "cyclone_hazard": make_feature("cyclone_hazard", "Very High", "IMD", "2024-01-01", "class"),
        "cgwb_groundwater_category": make_feature("cgwb_groundwater_category", "Safe", "CGWB", "2023-11-01", "category"),
    }

    sub_scores, overall, conf, conf_label, routing, checks = score_features(features, profile="village")
    assert overall is not None and 0 <= overall <= 100
    assert 0 < conf < 100
    pros, cons, unknowns = build_report_lists(checks)
    assert any("NH-16" in p for p in pros)
    assert any("Very High" in c for c in cons)
    assert any("hospital" in u.lower() for u in unknowns)

    report = AreaReport(
        report_id="test1234",
        lat=18.415,
        lon=84.045,
        profile="village",
        created_at="2026-11-29T12:00:00Z",
        gate=GateResult(passed=True, is_land=True, in_india=True, state="Andhra Pradesh", district="Srikakulam"),
        features=features,
        sub_scores=sub_scores,
        overall_score=overall,
        confidence_score=conf,
        confidence_label=conf_label,  # type: ignore[arg-type]
        routing_recommendation=routing,
        pros=pros,
        cons=cons,
        unknowns=unknowns,
        checks=checks,
        attributions=["Map data (c) OpenStreetMap contributors (ODbL)."],
    )

    pdf_path = export_report_pdf(report, tmp_path / "report.pdf")
    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 1000

    # Geo-JEPA deterministic encoding & disabled fast-track
    vals, mask = report_to_feature_vector(report)
    enc = GeoJEPAAreaEncoder()
    with torch.no_grad():
        emb1 = enc(torch.tensor(vals).unsqueeze(0), torch.tensor(mask).unsqueeze(0))
        emb2 = enc(torch.tensor(vals).unsqueeze(0), torch.tensor(mask).unsqueeze(0))
    assert torch.allclose(emb1, emb2)
    assert get_valuation_readiness().fast_track_enabled is False
