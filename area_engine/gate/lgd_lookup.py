"""LGD code lookup, state/district mismatch detection, and full Location Gate orchestrator."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from area_engine.config import EngineConfig
from area_engine.gate.boundaries import check_india_polygon, reverse_geocode_admin
from area_engine.gate.water_check import check_land_vs_water
from area_engine.store.cache import CacheStore
from area_engine.store.feature_schema import GateResult
from area_engine.store.provenance import make_feature


@lru_cache(maxsize=4)
def load_lgd_reference(path_str: str) -> dict[str, Any]:
    path = Path(path_str)
    if not path.exists():
        return {"states": {}, "districts": [], "metadata": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def _normalize(name: Optional[str]) -> str:
    if not name:
        return ""
    return " ".join(name.upper().replace("DISTRICT", "").replace("&", "AND").split())


def lookup_lgd_codes(
    state: Optional[str],
    district: Optional[str],
    config: EngineConfig,
) -> tuple[Optional[str], Optional[str], Optional[dict[str, Any]]]:
    """Return (lgd_state_code, lgd_district_code, matched_district_record)."""
    ref = load_lgd_reference(str(config.data_dir / "lgd_districts.json"))
    norm_state = _normalize(state)
    norm_dist = _normalize(district)

    state_info = ref.get("states", {}).get(norm_state)
    lgd_state_code = state_info.get("lgd_code") if state_info else None

    matched_rec: Optional[dict[str, Any]] = None
    lgd_district_code: Optional[str] = None
    for rec in ref.get("districts", []):
        aliases = [_normalize(rec["district"])] + [_normalize(a) for a in rec.get("aliases", [])]
        if norm_dist and norm_dist in aliases:
            if not norm_state or _normalize(rec["state"]) == norm_state:
                matched_rec = rec
                lgd_district_code = rec.get("lgd_district_code")
                if not lgd_state_code:
                    st_info = ref.get("states", {}).get(_normalize(rec["state"]))
                    lgd_state_code = st_info.get("lgd_code") if st_info else None
                break

    return lgd_state_code, lgd_district_code, matched_rec


def run_location_gate(
    lat: float,
    lon: float,
    config: EngineConfig,
    cache: CacheStore,
    stated_state: Optional[str] = None,
    stated_district: Optional[str] = None,
) -> GateResult:
    """Run Stage 1 Location Gate: inside India, land vs water, admin units, LGD & mismatch check."""
    checks = []

    poly_res = check_india_polygon(lat, lon, config)
    in_india_poly = poly_res["in_india_polygon"]

    # Reverse geocode via Nominatim if inside bbox (or to identify foreign country like Nepal)
    admin = (
        reverse_geocode_admin(lat, lon, config, cache)
        if poly_res["in_india_bbox"]
        else {
            "status": "not_found_in_map_data",
            "country_code": None,
            "country": None,
            "state": None,
            "district": None,
            "sub_district": None,
            "village_or_town": None,
            "source": "India bounding box",
            "dataset_date": "2024-01-01",
            "reason": "Coordinates outside India bounding box.",
        }
    )

    country_code = admin.get("country_code")
    in_india = bool(in_india_poly is True and (country_code in (None, "in")))
    if country_code is not None and country_code != "in":
        in_india = False

    checks.append(
        make_feature(
            feature="gate_in_india",
            value=in_india,
            source=poly_res["source"],
            dataset_date=poly_res["dataset_date"],
            detail=f"country_code={country_code}" if country_code else "outside India polygon",
            status="found",
        )
    )

    if not in_india:
        reason = (
            f"Location is outside India (resolved country: {admin.get('country') or 'outside India boundary'})."
            if country_code and country_code != "in"
            else "Location is outside India land boundary (ocean or foreign territory)."
        )
        return GateResult(
            passed=False,
            is_land=False if (in_india_poly is False and country_code is None) else True,
            in_india=False,
            state=admin.get("state"),
            district=admin.get("district"),
            sub_district=admin.get("sub_district"),
            village_or_town=admin.get("village_or_town"),
            border_area_flag=False,
            rejection_reason=reason,
            checks=checks,
        )

    # Water check (land polygon + ESA WorldCover class 80)
    water_res = check_land_vs_water(lat, lon, in_india_poly, config, cache)
    is_land = water_res["is_land"]
    checks.append(
        make_feature(
            feature="gate_is_land",
            value=is_land,
            source=water_res["source"],
            dataset_date=water_res["dataset_date"],
            detail=f"worldcover_class={water_res['worldcover_class']}" if water_res["worldcover_class"] is not None else None,
            status=water_res["status"],
            reason=water_res["reason"],
        )
    )

    if is_land is False:
        return GateResult(
            passed=False,
            is_land=False,
            in_india=True,
            state=admin.get("state"),
            district=admin.get("district"),
            sub_district=admin.get("sub_district"),
            village_or_town=admin.get("village_or_town"),
            border_area_flag=poly_res["border_area_flag"],
            rejection_reason=water_res["reason"] or "Location is in water.",
            checks=checks,
        )

    state = admin.get("state")
    district = admin.get("district")
    lgd_state_code, lgd_district_code, _ = lookup_lgd_codes(state, district, config)

    # Check stated vs resolved mismatch
    mismatch = False
    mismatch_detail = None
    if stated_state and state and _normalize(stated_state) != _normalize(state):
        mismatch = True
        mismatch_detail = f"Stated state '{stated_state}' differs from resolved state '{state}'."
    if stated_district and district and _normalize(stated_district) != _normalize(district):
        mismatch = True
        extra = f"Stated district '{stated_district}' differs from resolved district '{district}'."
        mismatch_detail = f"{mismatch_detail} {extra}".strip() if mismatch_detail else extra

    checks.append(
        make_feature(
            feature="gate_lgd_admin",
            value={"state": state, "district": district, "lgd_state_code": lgd_state_code, "lgd_district_code": lgd_district_code},
            source="LGD Reference + OSM Nominatim",
            dataset_date="2024-01-01",
            detail=mismatch_detail,
            status="found" if (state or district) else "unknown",
        )
    )

    return GateResult(
        passed=True,
        is_land=True,
        in_india=True,
        state=state,
        district=district,
        sub_district=admin.get("sub_district"),
        village_or_town=admin.get("village_or_town"),
        lgd_state_code=lgd_state_code,
        lgd_district_code=lgd_district_code,
        border_area_flag=poly_res["border_area_flag"],
        stated_mismatch=mismatch,
        mismatch_detail=mismatch_detail,
        rejection_reason=None,
        checks=checks,
    )
