"""PDF report generator using fpdf2 (works cleanly on Windows, Linux, and Google Colab)."""

from __future__ import annotations

from pathlib import Path
from fpdf import FPDF

from area_engine.store.feature_schema import AreaReport


def _safe_text(text: str) -> str:
    """Ensure text is Latin-1 compatible for standard PDF core fonts."""
    return (
        str(text)
        .replace("©", "(c)")
        .replace("–", "-")
        .replace("—", "-")
        .replace("→", "->")
        .encode("latin-1", errors="replace")
        .decode("latin-1")
    )


def _write_line(pdf: FPDF, h: float, text: str) -> None:
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, h, _safe_text(text), new_x="LMARGIN", new_y="NEXT")


def export_report_pdf(report: AreaReport, output_path: Path | str) -> Path:
    """Export an AreaReport to a structured PDF document."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header
    pdf.set_font("Helvetica", "B", 16)
    _write_line(pdf, 10, "VASTU AREA INTELLIGENCE REPORT")
    pdf.set_font("Helvetica", "", 9)
    _write_line(
        pdf,
        5,
        f"Report ID: {report.report_id}  |  Coords: ({report.lat:.5f}, {report.lon:.5f})  |  "
        f"Profile: {report.profile}  |  Generated: {report.created_at}",
    )
    _write_line(pdf, 5, f"Engine: {report.engine_version}  |  Rules: {report.rules_version}")
    pdf.ln(4)

    # Gate Summary
    pdf.set_font("Helvetica", "B", 12)
    _write_line(pdf, 7, "1. Location Gate")
    pdf.set_font("Helvetica", "", 10)
    gate = report.gate
    if not gate.passed:
        pdf.set_text_color(180, 30, 30)
        _write_line(pdf, 6, f"REJECTED: {gate.rejection_reason}")
        pdf.set_text_color(0, 0, 0)
    else:
        admin_str = (
            f"State: {gate.state or 'Unknown'} (LGD {gate.lgd_state_code or '-'})  |  "
            f"District: {gate.district or 'Unknown'} (LGD {gate.lgd_district_code or '-'})  |  "
            f"Locality: {gate.village_or_town or 'Unknown'}"
        )
        _write_line(pdf, 6, f"PASSED - Land in India. {admin_str}")
        if gate.border_area_flag:
            _write_line(pdf, 6, "Flag: Within 25 km of international border.")
        if gate.stated_mismatch:
            _write_line(pdf, 6, f"Flag: {gate.mismatch_detail}")
    pdf.ln(3)

    # Score Summary
    pdf.set_font("Helvetica", "B", 12)
    _write_line(pdf, 7, "2. Area Score & Confidence")
    pdf.set_font("Helvetica", "", 10)
    score_str = f"{report.overall_score}/100" if report.overall_score is not None else "N/A (Rejected)"
    _write_line(
        pdf,
        6,
        f"Overall Area Score: {score_str}  |  Data Confidence: {report.confidence_score}% ({report.confidence_label})",
    )
    _write_line(pdf, 6, f"Routing: {report.routing_recommendation}")
    pdf.ln(2)

    for grp, sub in report.sub_scores.items():
        s_val = f"{sub.score}/100" if sub.score is not None else "Unknown"
        _write_line(
            pdf,
            5,
            f"  - {grp}: {s_val} (weight {sub.weight:.2f}, {sub.found_count}/{sub.total_count} checks found)",
        )
    pdf.ln(3)

    # Pros / Cons / Unknowns
    for title, items in [("3. Pros", report.pros), ("4. Cons", report.cons), ("5. Unknowns", report.unknowns)]:
        pdf.set_font("Helvetica", "B", 11)
        _write_line(pdf, 7, title)
        pdf.set_font("Helvetica", "", 9)
        if not items:
            _write_line(pdf, 5, "  None.")
        else:
            for item in items:
                _write_line(pdf, 5, f"  * {item}")
        pdf.ln(2)

    # Feature Provenance Table
    if report.features:
        pdf.set_font("Helvetica", "B", 11)
        _write_line(pdf, 7, "6. Measured Features & Provenance")
        pdf.set_font("Helvetica", "", 8)
        for fname, rec in sorted(report.features.items()):
            val_str = (
                f"{rec.value} {rec.unit or ''}".strip()
                if rec.status == "found"
                else f"[{rec.status}] {rec.reason or ''}"
            )
            _write_line(pdf, 4.5, f"{fname}: {val_str} | Source: {rec.source} ({rec.dataset_date or 'undated'})")
        pdf.ln(3)

    # Attributions
    pdf.set_font("Helvetica", "B", 10)
    _write_line(pdf, 6, "7. Data Attributions")
    pdf.set_font("Helvetica", "", 8)
    for attr in report.attributions:
        _write_line(pdf, 4.5, f"  - {attr}")

    pdf.output(str(out))
    return out
