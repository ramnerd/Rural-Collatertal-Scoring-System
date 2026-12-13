"""Location Gate tests (Arabian Sea, Kathmandu, Narasannapeta, district mismatch)."""

from __future__ import annotations

from unittest.mock import patch

from area_engine.config import get_config
from area_engine.gate.lgd_lookup import run_location_gate
from area_engine.store.cache import CacheStore


def test_arabian_sea_rejected(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    gate = run_location_gate(15.0, 70.0, cfg, cache)
    assert gate.passed is False
    assert gate.in_india is False
    assert gate.rejection_reason is not None


def test_kathmandu_rejected(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    with patch("area_engine.gate.boundaries._nominatim_reverse") as mock_nom:
        mock_nom.return_value = {"address": {"country_code": "np", "country": "Nepal", "city": "Kathmandu"}}
        gate = run_location_gate(27.7172, 85.3240, cfg, cache)
    assert gate.passed is False
    assert gate.in_india is False


def test_narasannapeta_passes_and_flags_mismatch(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    with (
        patch("area_engine.gate.boundaries._nominatim_reverse") as mock_nom,
        patch("area_engine.gate.water_check.fetch_worldcover_point_and_buffer") as mock_wc,
    ):
        mock_nom.return_value = {
            "address": {
                "country_code": "in",
                "country": "India",
                "state": "Andhra Pradesh",
                "state_district": "Srikakulam",
                "town": "Narasannapeta",
            }
        }
        mock_wc.return_value = {
            "status": "found",
            "point_class": 50,
            "source": "ESA WorldCover 10 m",
            "dataset_date": "2021-01-01",
        }
        gate = run_location_gate(18.4150, 84.0450, cfg, cache, stated_district="Guntur")

    assert gate.passed is True
    assert gate.is_land is True
    assert gate.in_india is True
    assert gate.lgd_state_code == "28"
    assert gate.lgd_district_code == "519"
    assert gate.stated_mismatch is True
    assert "Guntur" in (gate.mismatch_detail or "")


def test_worldcover_water_pixel_rejects(tmp_path):
    cfg = get_config()
    cache = CacheStore(tmp_path / "cache.sqlite")
    with (
        patch("area_engine.gate.boundaries._nominatim_reverse") as mock_nom,
        patch("area_engine.gate.water_check.fetch_worldcover_point_and_buffer") as mock_wc,
    ):
        mock_nom.return_value = {
            "address": {"country_code": "in", "country": "India", "state": "Telangana", "state_district": "Hyderabad"}
        }
        mock_wc.return_value = {
            "status": "found",
            "point_class": 80,  # Permanent water body (Hussain Sagar)
            "source": "ESA WorldCover 10 m",
            "dataset_date": "2021-01-01",
        }
        gate = run_location_gate(17.4239, 78.4738, cfg, cache)

    assert gate.passed is False
    assert gate.is_land is False
    assert "Permanent Water" in (gate.rejection_reason or "")
