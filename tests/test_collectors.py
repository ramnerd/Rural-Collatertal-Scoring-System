"""Collector resilience, outage simulation, thin-map handling, and deterministic caching tests."""

from __future__ import annotations

from unittest.mock import patch

from area_engine.collectors.osm_amenities import collect_osm_amenities
from area_engine.collectors.osm_roads import collect_osm_roads
from area_engine.collectors.viirs import collect_viirs
from area_engine.config import get_config
from area_engine.store.cache import CacheStore
from area_engine.free_maps_adapter import collect_free_maps_features


def test_outage_marks_unknown_without_crashing(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    with (
        patch("area_engine.collectors.osm_roads.post_overpass", side_effect=RuntimeError("504 Gateway Timeout")),
        patch("area_engine.collectors.osm_roads._fallback_roads_photon_osrm", return_value={"status": "unknown", "reason": "fallback failed"}),
    ):
        feats = collect_osm_roads(18.4150, 84.0450, cfg, cache)

    assert feats["dist_nearest_nh_km"].status == "unknown"
    assert feats["dist_nearest_nh_km"].value is None
    assert "504 Gateway Timeout" in (feats["dist_nearest_nh_km"].reason or "")


def test_thin_map_coverage_reports_not_found_in_map_data(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    with patch("area_engine.collectors.osm_amenities.post_overpass", return_value={"elements": []}):
        feats = collect_osm_amenities(18.4150, 84.0450, cfg, cache)

    assert feats["dist_hospital_km"].status == "not_found_in_map_data"
    assert "not found in map data" in (feats["dist_hospital_km"].reason or "")
    assert feats["building_count_500m"].value == 0


def test_osm_roads_metric_distance_and_caching(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    sample_overpass = {
        "elements": [
            {
                "type": "way",
                "tags": {"highway": "trunk", "ref": "NH 16", "name": "Kolkata - Chennai Highway"},
                "geometry": [{"lat": 18.4200, "lon": 84.0400}, {"lat": 18.4250, "lon": 84.0500}],
            }
        ]
    }
    with patch("area_engine.collectors.osm_roads.post_overpass", return_value=sample_overpass) as mock_op:
        f1 = collect_osm_roads(18.4150, 84.0450, cfg, cache)
        f2 = collect_osm_roads(18.4150, 84.0450, cfg, cache)

    # Second call must be served from SQLite cache without hitting Overpass again
    assert mock_op.call_count == 1
    assert f1["dist_nearest_nh_km"].status == "found"
    assert f1["dist_nearest_nh_km"].detail == "NH-16"
    assert f1["dist_nearest_nh_km"].value == f2["dist_nearest_nh_km"].value


def test_viirs_unconfigured_token_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setenv("NASA_EARTHDATA_TOKEN", "")
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    feats = collect_viirs(18.4150, 84.0450, cfg, cache)
    assert feats["viirs_radiance_500m"].status == "unknown"
    assert "NASA_EARTHDATA_TOKEN" in (feats["viirs_radiance_500m"].reason or "")


def test_free_maps_adapter_maps_population_and_roads(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")

    class FakeCore:
        @staticmethod
        def evaluate(lat, lon, scoring_only=False):
            return {
                "status": "VALID_LAND",
                "factors": {
                    "nearest_nh": {
                        "status": "measured",
                        "value": 2.5,
                        "source": "MoRTH",
                        "dataset_date": "2024",
                        "nearest": {"name": "NH 48", "ref": "NH-48"},
                    },
                },
                "development": {
                    "population": {
                        "source": "WorldPop",
                        "dataset_date": "2025",
                        "areas": {
                            "1": {
                                "provider_aggregate": True,
                                "density_people_km2": 1500.0,
                                "value": 4700.0,
                            }
                        },
                    }
                },
                "night_lights": {},
            }

    with patch("area_engine.free_maps_adapter._load_free_maps_core", return_value=FakeCore):
        features = collect_free_maps_features(19.268, 73.0282, cfg, cache)

    assert features["dist_nearest_nh_km"].value == 2.5
    assert features["dist_nearest_nh_km"].detail == "NH-48"
    assert features["worldpop_density_1km"].value == 1500.0
    assert features["worldpop_pop_1km"].value == 4700.0
