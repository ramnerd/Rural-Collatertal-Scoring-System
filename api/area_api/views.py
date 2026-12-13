"""REST API views and Leaflet map UI for Vastu Area Intelligence Engine."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from urllib.parse import urlencode

import requests

from django.http import FileResponse, HttpRequest, HttpResponse
from django.shortcuts import render
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from area_engine.config import get_config
from area_engine.models.geo_jepa import get_valuation_readiness
from area_engine.pipeline import evaluate_location
from area_engine.report.pdf_export import export_report_pdf
from area_engine.scoring.engine import load_scoring_profile
from area_engine.store.cache import CacheStore


def _check_api_token(request: HttpRequest) -> bool:
    expected = os.getenv("AREA_ENGINE_API_TOKEN", "").strip()
    if not expected:
        return True
    auth = request.headers.get("Authorization", "")
    return auth == f"Bearer {expected}"


def map_ui(request: HttpRequest) -> HttpResponse:
    """Serve the interactive Leaflet + OpenStreetMap Area Intelligence UI."""
    return render(request, "leaflet_map.html")


@api_view(["POST"])
def evaluate_area_view(request) -> Response:
    """POST /api/v1/area/evaluate -> run full 5-stage Area Intelligence Engine."""
    if not _check_api_token(request):
        return Response({"detail": "Invalid or missing Bearer token."}, status=status.HTTP_401_UNAUTHORIZED)

    data = request.data or {}
    try:
        lat = float(data["lat"])
        lon = float(data["lon"])
    except (KeyError, TypeError, ValueError):
        return Response(
            {"detail": "Valid numeric 'lat' and 'lon' are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return Response({"detail": "Coordinates out of valid WGS84 range."}, status=status.HTTP_400_BAD_REQUEST)

    profile = data.get("profile", "town")
    if profile not in ("town", "peri_urban", "village"):
        return Response(
            {"detail": "Invalid 'profile'. Must be 'town', 'peri_urban', or 'village'."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    report = evaluate_location(
        lat=lat,
        lon=lon,
        profile=profile,
        stated_state=data.get("stated_state"),
        stated_district=data.get("stated_district"),
        valuer_land_use_zone=data.get("valuer_land_use_zone"),
        valuer_land_use_source=data.get("valuer_land_use_source"),
        valuer_land_use_date=data.get("valuer_land_use_date"),
    )
    return Response(report.model_dump(), status=status.HTTP_200_OK)


@api_view(["GET"])
def get_report_view(request, report_id: str) -> Response:
    """GET /api/v1/area/{report_id} -> fetch saved report verbatim."""
    if not _check_api_token(request):
        return Response({"detail": "Invalid or missing Bearer token."}, status=status.HTTP_401_UNAUTHORIZED)

    cfg = get_config()
    store = CacheStore(cfg.cache_db)
    report = store.get_report(report_id)
    if report is None:
        return Response({"detail": f"Report '{report_id}' not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response(report.model_dump(), status=status.HTTP_200_OK)


@api_view(["GET"])
def get_report_pdf_view(request, report_id: str):
    """GET /api/v1/area/{report_id}/pdf -> download PDF area report."""
    if not _check_api_token(request):
        return Response({"detail": "Invalid or missing Bearer token."}, status=status.HTTP_401_UNAUTHORIZED)

    cfg = get_config()
    store = CacheStore(cfg.cache_db)
    report = store.get_report(report_id)
    if report is None:
        return Response({"detail": f"Report '{report_id}' not found."}, status=status.HTTP_404_NOT_FOUND)

    tmp_dir = Path(tempfile.gettempdir())
    pdf_path = tmp_dir / f"vastu_area_report_{report_id}.pdf"
    export_report_pdf(report, pdf_path)
    return FileResponse(open(pdf_path, "rb"), as_attachment=True, filename=f"vastu_area_report_{report_id}.pdf")


@api_view(["GET"])
def sources_status_view(request) -> Response:
    """GET /api/v1/sources/status -> health of each data source + Phase 6 valuation gate."""
    cfg = get_config()
    store = CacheStore(cfg.cache_db)
    health = [h.model_dump() for h in store.list_source_health()]
    val_status = get_valuation_readiness()
    return Response(
        {
            "sources": health,
            "valuation_gate": {
                "fast_track_enabled": val_status.fast_track_enabled,
                "price_model_trained": val_status.price_model_trained,
                "required_max_mape_pct": val_status.required_max_mape_pct,
                "reason": val_status.reason,
            },
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
def rules_view(request) -> Response:
    """GET /api/v1/rules -> return transparent YAML scoring thresholds & weights."""
    return Response(
        {
            "town": load_scoring_profile("town"),
            "peri_urban": load_scoring_profile("peri_urban"),
            "village": load_scoring_profile("village"),
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
def geocode_place_view(request) -> Response:
    """GET /api/v1/geocode?q=... -> return one India place result."""
    query = (request.query_params.get("q") or "").strip()
    if not query:
        return Response({"detail": "A place query is required."}, status=status.HTTP_400_BAD_REQUEST)

    params = urlencode({
        "format": "jsonv2",
        "countrycodes": "in",
        "limit": 1,
        "addressdetails": 1,
        "q": query,
    })
    headers = {"User-Agent": "VastuAreaIntelligence/1.0"}
    try:
        response = requests.get(
            f"https://nominatim.openstreetmap.org/search?{params}",
            headers=headers,
            timeout=(5, 8),
        )
        response.raise_for_status()
        matches = response.json()
        if matches:
            match = matches[0]
            return Response({
                "lat": float(match["lat"]),
                "lon": float(match["lon"]),
                "display_name": match.get("display_name"),
                "provider": "Nominatim",
            })
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass

    try:
        photon_params = urlencode({
            "limit": 1,
            "lang": "en",
            "bbox": "68.0,6.0,98.0,37.5",
            "q": query,
        })
        response = requests.get(
            f"https://photon.komoot.io/api/?{photon_params}",
            headers=headers,
            timeout=(5, 8),
        )
        response.raise_for_status()
        features = response.json().get("features", [])
        if features:
            properties = features[0].get("properties", {})
            coordinates = features[0].get("geometry", {}).get("coordinates", [])
            if len(coordinates) >= 2:
                name_parts = [
                    properties.get("name"),
                    properties.get("county"),
                    properties.get("state"),
                    properties.get("country"),
                ]
                display_name = ", ".join(str(part) for part in name_parts if part)
                return Response({
                    "lat": float(coordinates[1]),
                    "lon": float(coordinates[0]),
                    "display_name": display_name,
                    "provider": "Photon",
                })
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass

    return Response({"detail": f"No Indian place found for '{query}'.", "match": None},
                    status=status.HTTP_404_NOT_FOUND)
