"""Transparent YAML-driven scoring engine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from area_engine.store.feature_schema import CheckResult, FeatureRecord, SubScore, Verdict

RULES_DIR = Path(__file__).resolve().parent / "rules"


def load_scoring_profile(profile: str) -> dict[str, Any]:
    """Load YAML scoring rules for 'town', 'peri_urban', or 'village'."""
    if profile not in ("town", "peri_urban", "village"):
        raise ValueError(f"Unsupported profile '{profile}'. Expected town, peri_urban, or village.")
    path = RULES_DIR / f"{profile}.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _evaluate_rule(rule: dict[str, Any], feat: FeatureRecord | None) -> tuple[Verdict, str]:
    if feat is None or feat.status != "found" or feat.value is None:
        reason = feat.reason if feat and feat.reason else "Data unavailable"
        return "unknown", f"{rule['label']}: unknown ({reason})"

    val = feat.value
    detail = feat.detail or "measured"
    rtype = rule["type"]

    if rtype == "min_numeric":
        num = float(val)
        if num <= float(rule["pro_max"]):
            verdict: Verdict = "pro"
            tmpl = rule["pro_text"]
        elif num <= float(rule["neutral_max"]):
            verdict = "neutral"
            tmpl = rule["neutral_text"]
        else:
            verdict = "con"
            tmpl = rule["con_text"]
    elif rtype == "max_numeric":
        num = float(val)
        if num >= float(rule["pro_min"]):
            verdict = "pro"
            tmpl = rule["pro_text"]
        elif num >= float(rule["neutral_min"]):
            verdict = "neutral"
            tmpl = rule["neutral_text"]
        else:
            verdict = "con"
            tmpl = rule["con_text"]
    elif rtype == "categorical":
        sval = str(val)
        if sval in rule.get("pro_values", []):
            verdict = "pro"
            tmpl = rule["pro_text"]
        elif sval in rule.get("neutral_values", []):
            verdict = "neutral"
            tmpl = rule["neutral_text"]
        else:
            verdict = "con"
            tmpl = rule["con_text"]
    else:
        return "unknown", f"{rule['label']}: unsupported rule type '{rtype}'"

    text = tmpl.format(value=val, detail=detail)
    return verdict, text


VERDICT_POINTS = {
    "pro": 100.0,
    "neutral": 60.0,
    "con": 15.0,
}


def score_features(
    features: dict[str, FeatureRecord],
    profile: str = "town",
) -> tuple[dict[str, SubScore], float | None, float, str, str, list[CheckResult]]:
    """Score all rules in the YAML profile.

    Returns:
        (sub_scores, overall_score, confidence_score, confidence_label, routing_recommendation, check_results)
    """
    cfg = load_scoring_profile(profile)
    weights: dict[str, float] = cfg["weights"]
    rules: list[dict[str, Any]] = cfg["checks"]

    check_results: list[CheckResult] = []
    group_points: dict[str, list[float]] = {g: [] for g in weights}
    group_totals: dict[str, int] = {g: 0 for g in weights}

    for rule in rules:
        grp = rule["group"]
        group_totals[grp] = group_totals.get(grp, 0) + 1
        feat = features.get(rule["feature"])
        verdict, explanation = _evaluate_rule(rule, feat)

        if verdict != "unknown":
            group_points.setdefault(grp, []).append(VERDICT_POINTS[verdict])

        check_results.append(
            CheckResult(
                group=grp,
                check_id=rule["id"],
                label=rule["label"],
                verdict=verdict,
                value=feat.value if feat else None,
                unit=feat.unit if feat else None,
                source=feat.source if feat else None,
                dataset_date=feat.dataset_date if feat else None,
                explanation=explanation,
            )
        )

    sub_scores: dict[str, SubScore] = {}
    weighted_sum = 0.0
    weight_used = 0.0
    total_found = 0
    total_checks = 0

    for grp, w in weights.items():
        pts = group_points.get(grp, [])
        tot = group_totals.get(grp, 0)
        total_found += len(pts)
        total_checks += tot
        grp_score = round(sum(pts) / len(pts), 1) if pts else None
        sub_scores[grp] = SubScore(
            group=grp,
            score=grp_score,
            max_score=100.0,
            weight=w,
            found_count=len(pts),
            total_count=tot,
        )
        if grp_score is not None:
            weighted_sum += grp_score * w
            weight_used += w

    overall_score = round(weighted_sum / weight_used, 1) if weight_used > 0 else None
    confidence_score = round((total_found / max(1, total_checks)) * 100.0, 1)

    if confidence_score >= 75.0:
        confidence_label = "high"
        routing_rec = "Proceed to valuer review (high data completeness)"
    elif confidence_score >= 45.0:
        confidence_label = "medium"
        routing_rec = "Route to human valuer with flagged data gaps"
    else:
        confidence_label = "low"
        routing_rec = "Route to human valuer (low data completeness; manual verification required)"

    return sub_scores, overall_score, confidence_score, confidence_label, routing_rec, check_results
