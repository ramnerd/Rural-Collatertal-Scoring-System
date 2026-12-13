"""Versioned Pydantic schemas for features, gate results, scoring, and area reports."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from area_engine import ENGINE_VERSION, RULES_VERSION


FeatureStatus = Literal["found", "unknown", "not_found_in_map_data"]
Verdict = Literal["pro", "neutral", "con", "unknown"]


class FeatureRecord(BaseModel):
    """Single measured or queried feature with full provenance."""

    feature: str
    value: Optional[Any] = None
    unit: Optional[str] = None
    detail: Optional[str] = None
    source: str
    dataset_date: Optional[str] = None
    fetched_at: str
    resolution_m: Optional[float] = None
    status: FeatureStatus
    reason: Optional[str] = None
    engine_version: str = ENGINE_VERSION
    rules_version: str = RULES_VERSION


class GateResult(BaseModel):
    """Result of Stage 1: Location Gate."""

    passed: bool
    is_land: Optional[bool] = None
    in_india: Optional[bool] = None
    state: Optional[str] = None
    district: Optional[str] = None
    sub_district: Optional[str] = None
    village_or_town: Optional[str] = None
    lgd_state_code: Optional[str] = None
    lgd_district_code: Optional[str] = None
    border_area_flag: bool = False
    stated_mismatch: bool = False
    mismatch_detail: Optional[str] = None
    rejection_reason: Optional[str] = None
    checks: list[FeatureRecord] = Field(default_factory=list)


class CheckResult(BaseModel):
    """Evaluation of one rule against measured features."""

    group: str
    check_id: str
    label: str
    verdict: Verdict
    value: Optional[Any] = None
    unit: Optional[str] = None
    source: Optional[str] = None
    dataset_date: Optional[str] = None
    explanation: str


class SubScore(BaseModel):
    """Sub-score for one evaluation group."""

    group: str
    score: Optional[float] = None
    max_score: float = 100.0
    weight: float = 0.0
    found_count: int = 0
    total_count: int = 0


class SourceHealth(BaseModel):
    """Operational health record for a single data source."""

    source_name: str
    status: Literal["ok", "degraded", "error", "unconfigured", "unknown"] = "unknown"
    last_success_at: Optional[str] = None
    last_error_at: Optional[str] = None
    last_error: Optional[str] = None
    dataset_date: Optional[str] = None


class AreaReport(BaseModel):
    """Complete, traceable, repeatable Area Intelligence Report."""

    report_id: str
    lat: float
    lon: float
    profile: Literal["town", "peri_urban", "village"]
    created_at: str
    engine_version: str = ENGINE_VERSION
    rules_version: str = RULES_VERSION
    gate: GateResult
    features: dict[str, FeatureRecord] = Field(default_factory=dict)
    sub_scores: dict[str, SubScore] = Field(default_factory=dict)
    overall_score: Optional[float] = None
    confidence_score: float = 0.0
    confidence_label: Literal["high", "medium", "low", "rejected"] = "low"
    routing_recommendation: str = "Route to human valuer"
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    checks: list[CheckResult] = Field(default_factory=list)
    attributions: list[str] = Field(default_factory=list)
