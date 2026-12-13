"""Django REST API end-to-end tests using Django test client."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import django
from django.test import Client

API_DIR = Path(__file__).resolve().parent.parent / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vastu_site.settings")
django.setup()


def test_rules_and_sources_endpoints():
    client = Client()
    r1 = client.get("/api/v1/rules")
    assert r1.status_code == 200
    assert "town" in r1.json() and "village" in r1.json()

    r2 = client.get("/api/v1/sources/status")
    assert r2.status_code == 200
    assert r2.json()["valuation_gate"]["fast_track_enabled"] is False


def test_map_ui_uses_modern_app_layout():
    client = Client()
    response = client.get("/")
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert "Vastu Area Intelligence" in html
    assert 'class="workspace"' in html
    assert 'class="header-search"' in html
    assert 'id="map"' in html
    assert "async function searchPlace()" in html
    assert "/api/v1/geocode?q=" in html


def test_geocode_endpoint(monkeypatch):
    client = Client()
    with patch("area_api.views.requests.get") as mock_get:
        mock_get.return_value.raise_for_status.return_value = None
        mock_get.return_value.json.return_value = [{
            "lat": "18.5213738",
            "lon": "73.8545071",
            "display_name": "Pune, Maharashtra, India",
        }]
        response = client.get("/api/v1/geocode?q=Pune")

    assert response.status_code == 200
    assert response.json()["lat"] == 18.5213738
    assert response.json()["provider"] == "Nominatim"


def test_evaluate_rejects_arabian_sea_and_retrieves_report(tmp_path, monkeypatch):
    monkeypatch.setenv("AREA_ENGINE_CACHE_DB", str(tmp_path / "api_cache.sqlite"))
    client = Client()

    resp = client.post(
        "/api/v1/area/evaluate",
        data={"lat": 15.0, "lon": 70.0, "profile": "town"},
        content_type="application/json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["gate"]["passed"] is False
    assert body["overall_score"] is None
    assert body["confidence_label"] == "rejected"

    report_id = body["report_id"]
    fetched = client.get(f"/api/v1/area/{report_id}")
    assert fetched.status_code == 200
    assert fetched.json()["report_id"] == report_id

    pdf_resp = client.get(f"/api/v1/area/{report_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp["Content-Type"] == "application/pdf"
