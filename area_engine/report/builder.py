"""Template-based pros, cons, and unknowns writer with source & date on every line."""

from __future__ import annotations

from area_engine.store.feature_schema import CheckResult


def build_report_lists(checks: list[CheckResult]) -> tuple[list[str], list[str], list[str]]:
    """Convert evaluated CheckResults into sourced pros, cons, and unknowns."""
    pros: list[str] = []
    cons: list[str] = []
    unknowns: list[str] = []

    for chk in checks:
        src = chk.source or "Unknown source"
        dt = chk.dataset_date or "undated"
        line = f"{chk.explanation} [Source: {src}, {dt}]"

        if chk.verdict == "pro":
            pros.append(line)
        elif chk.verdict == "con":
            cons.append(line)
        elif chk.verdict == "unknown":
            unknowns.append(line)

    return pros, cons, unknowns
