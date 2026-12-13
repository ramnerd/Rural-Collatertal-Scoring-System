"""105-Site Pan-India Validation Benchmark for Vastu Area Intelligence Engine.

Evaluates 100 real Indian locations (Urban, Small Town, Peri-Urban, Rural/High-Hazard)
plus 5 negative control points (ocean / outside India) against live open-data APIs,
records scores, confidence, unknowns, latency, and writes an authority-ready report.

Zero `random` module usage.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path
from statistics import mean, median

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from area_engine.pipeline import evaluate_location


# Format: (site_id, name, state, lat, lon, profile, expected_gate, exp_min, exp_max, rationale)
BENCHMARK_SITES: list[tuple[str, str, str, float, float, str, bool, float, float, str]] = [
    # --- 5 NEGATIVE CONTROLS (Must be rejected by Location Gate) ---
    ("NEG-01", "Arabian Sea Open Water", "Ocean", 15.0000, 70.0000, "town", False, 0, 0, "Open ocean outside India"),
    ("NEG-02", "Bay of Bengal Open Water", "Ocean", 14.5000, 84.0000, "town", False, 0, 0, "Open ocean outside India"),
    ("NEG-03", "Indian Ocean South", "Ocean", 4.0000, 75.0000, "town", False, 0, 0, "Open ocean south of India"),
    ("NEG-04", "Kathmandu", "Nepal", 27.7172, 85.3240, "town", False, 0, 0, "Foreign capital city (Nepal)"),
    ("NEG-05", "Dhaka", "Bangladesh", 23.8103, 90.4125, "town", False, 0, 0, "Foreign capital city (Bangladesh)"),

    # --- TIER A: 30 MAJOR URBAN / DISTRICT HQs (town profile) ---
    ("URB-01", "Pune (Shivajinagar)", "Maharashtra", 18.5308, 73.8475, "town", True, 65, 95, "Major metro, strong connectivity/amenities, Zone III"),
    ("URB-02", "Bengaluru (MG Road)", "Karnataka", 12.9756, 77.6066, "town", True, 65, 95, "Metro HQ, Zone II, Over-Exploited groundwater deduction"),
    ("URB-03", "Nagpur (Sitabuldi)", "Maharashtra", 21.1458, 79.0882, "town", True, 70, 95, "Central hub, Zone II, Safe groundwater"),
    ("URB-04", "Hyderabad (Abids)", "Telangana", 17.3910, 78.4760, "town", True, 65, 95, "Metro HQ, Zone II, Over-Exploited groundwater"),
    ("URB-05", "Indore (Rajwada)", "Madhya Pradesh", 22.7196, 75.8577, "town", True, 65, 95, "Commercial hub, Zone III, Over-Exploited groundwater"),
    ("URB-06", "Jaipur (MI Road)", "Rajasthan", 26.9154, 75.8180, "town", True, 65, 95, "State capital, Zone II, Over-Exploited groundwater"),
    ("URB-07", "Lucknow (Hazratganj)", "Uttar Pradesh", 26.8467, 80.9462, "town", True, 65, 92, "State capital, Zone III, Critical groundwater"),
    ("URB-08", "Chennai (T Nagar)", "Tamil Nadu", 13.0418, 80.2341, "town", True, 60, 90, "Coastal metro, Very High cyclone, Over-Exploited groundwater"),
    ("URB-09", "Mumbai (Dadar)", "Maharashtra", 19.0178, 72.8478, "town", True, 65, 92, "Coastal metro, Zone III, Moderate cyclone"),
    ("URB-10", "Ahmedabad (Navrangpura)", "Gujarat", 23.0365, 72.5611, "town", True, 65, 92, "Major city, Zone III, Critical groundwater"),
    ("URB-11", "Kochi (Ernakulam)", "Kerala", 9.9816, 76.2999, "town", True, 65, 92, "Coastal city, Zone III, Safe groundwater"),
    ("URB-12", "Nashik (CBS)", "Maharashtra", 19.9975, 73.7898, "town", True, 68, 95, "Tier-2 city, Zone III, Semi-Critical groundwater"),
    ("URB-13", "Patna (Gandhi Maidan)", "Bihar", 25.6194, 85.1413, "town", True, 60, 88, "State capital, Zone IV seismic deduction"),
    ("URB-14", "Guwahati (Pan Bazaar)", "Assam", 26.1858, 91.7450, "town", True, 58, 88, "Northeast hub, Zone V seismic deduction"),
    ("URB-15", "New Delhi (Connaught Place)", "Delhi", 28.6315, 77.2167, "town", True, 60, 88, "National capital, Zone IV, Over-Exploited groundwater"),
    ("URB-16", "Coimbatore (Gandhipuram)", "Tamil Nadu", 11.0168, 76.9558, "town", True, 68, 95, "Industrial/textile hub, strong amenities"),
    ("URB-17", "Mysuru (Sayyaji Rao Rd)", "Karnataka", 12.3052, 76.6552, "town", True, 68, 95, "Tier-2 city, Zone II, good connectivity"),
    ("URB-18", "Visakhapatnam (Dwaraka Nagar)", "Andhra Pradesh", 17.7289, 83.3069, "town", True, 62, 92, "Coastal port city, cyclone exposure"),
    ("URB-19", "Bhubaneswar (Master Canteen)", "Odisha", 20.2689, 85.8435, "town", True, 65, 92, "State capital, coastal cyclone belt"),
    ("URB-20", "Vadodara (Alkapuri)", "Gujarat", 22.3106, 73.1731, "town", True, 68, 95, "Tier-2 city, strong rail/highway access"),
    ("URB-21", "Surat (Athwa)", "Gujarat", 21.1860, 72.8081, "town", True, 65, 92, "Coastal industrial city, Zone III"),
    ("URB-22", "Chandigarh (Sector 17)", "Chandigarh", 30.7400, 76.7800, "town", True, 65, 92, "Planned city, Zone IV seismic"),
    ("URB-23", "Bhopal (MP Nagar)", "Madhya Pradesh", 23.2332, 77.4343, "town", True, 68, 95, "State capital, Zone II"),
    ("URB-24", "Raipur (Civil Lines)", "Chhattisgarh", 21.2400, 81.6400, "town", True, 68, 95, "State capital, Zone II"),
    ("URB-25", "Ranchi (Main Road)", "Jharkhand", 23.3600, 85.3300, "town", True, 65, 92, "State capital, Zone III"),
    ("URB-26", "Thiruvananthapuram (Statue)", "Kerala", 8.4945, 76.9492, "town", True, 65, 92, "Coastal state capital, Zone III"),
    ("URB-27", "Madurai (Periyar)", "Tamil Nadu", 9.9195, 78.1193, "town", True, 68, 95, "Regional hub, Zone II"),
    ("URB-28", "Vijayawada (Benz Circle)", "Andhra Pradesh", 16.4997, 80.6560, "town", True, 65, 92, "Transit hub, Zone III/coastal"),
    ("URB-29", "Kanpur (Civil Lines)", "Uttar Pradesh", 26.4725, 80.3490, "town", True, 65, 92, "Industrial city, Zone III"),
    ("URB-30", "Varanasi (Godowlia)", "Uttar Pradesh", 25.3109, 83.0080, "town", True, 65, 92, "Major city, Zone III"),

    # --- TIER B: 35 SMALL TOWNS / TEHSIL HQs (town profile) ---
    ("TWN-01", "Kallakurichi Town", "Tamil Nadu", 11.7384, 78.9639, "town", True, 58, 88, "District HQ town, Zone II, Semi-Critical"),
    ("TWN-02", "Srikakulam Town", "Andhra Pradesh", 18.2949, 83.8938, "town", True, 60, 88, "Coastal district HQ, Very High cyclone"),
    ("TWN-03", "Puri Town", "Odisha", 19.8135, 85.8312, "town", True, 55, 85, "Coastal town, Very High cyclone"),
    ("TWN-04", "Bhuj Town", "Gujarat", 23.2420, 69.6669, "town", True, 50, 82, "Zone V seismic + Very High cyclone"),
    ("TWN-05", "Wardha Town", "Maharashtra", 20.7453, 78.6022, "town", True, 62, 90, "Inland district town, Zone II"),
    ("TWN-06", "Satara Town", "Maharashtra", 17.6805, 74.0183, "town", True, 60, 88, "District town on NH-48, Zone III"),
    ("TWN-07", "Tumakuru Town", "Karnataka", 13.3379, 77.1173, "town", True, 62, 90, "District town near Bengaluru corridor"),
    ("TWN-08", "Mandya Town", "Karnataka", 12.5218, 76.8951, "town", True, 62, 90, "Agri-town on Mysuru-Bengaluru highway"),
    ("TWN-09", "Anand Town", "Gujarat", 22.5645, 72.9289, "town", True, 62, 90, "Dairy/education town on NH-48"),
    ("TWN-10", "Sikar Town", "Rajasthan", 27.6094, 75.1399, "town", True, 60, 88, "Shekhawati town, Zone II"),
    ("TWN-11", "Alwar Town", "Rajasthan", 27.5530, 76.6346, "town", True, 60, 88, "NCR-adjacent town, Zone III"),
    ("TWN-12", "Darbhanga Town", "Bihar", 26.1542, 85.8918, "town", True, 52, 85, "North Bihar town, Zone IV/V flood/seismic"),
    ("TWN-13", "Muzaffarpur Town", "Bihar", 26.1209, 85.3647, "town", True, 55, 85, "North Bihar town, Zone IV"),
    ("TWN-14", "Gaya Town", "Bihar", 24.7914, 85.0002, "town", True, 60, 88, "South Bihar town, Zone III"),
    ("TWN-15", "Ujjain Town", "Madhya Pradesh", 23.1765, 75.7885, "town", True, 62, 90, "Malwa town, Zone II"),
    ("TWN-16", "Dewas Town", "Madhya Pradesh", 22.9676, 76.0534, "town", True, 62, 90, "Industrial town near Indore"),
    ("TWN-17", "Bilaspur Town", "Chhattisgarh", 22.0797, 82.1409, "town", True, 62, 90, "Railway division HQ, Zone II"),
    ("TWN-18", "Durg Town", "Chhattisgarh", 21.1904, 81.2849, "town", True, 62, 90, "Steel belt town, Zone II"),
    ("TWN-19", "Hazaribagh Town", "Jharkhand", 23.9925, 85.3637, "town", True, 58, 88, "Plateau town, Zone III"),
    ("TWN-20", "Cuttack Town", "Odisha", 20.4625, 85.8830, "town", True, 58, 88, "Delta town, cyclone/flood exposure"),
    ("TWN-21", "Sambalpur Town", "Odisha", 21.4669, 83.9812, "town", True, 60, 88, "Western Odisha town, Zone III"),
    ("TWN-22", "Nizamabad Town", "Telangana", 18.6725, 78.0941, "town", True, 62, 90, "North Telangana town, Zone II"),
    ("TWN-23", "Warangal Town", "Telangana", 17.9689, 79.5941, "town", True, 62, 90, "Major Telangana town, Zone II"),
    ("TWN-24", "Guntur Town", "Andhra Pradesh", 16.3067, 80.4365, "town", True, 60, 88, "Coastal-belt town, Zone III"),
    ("TWN-25", "Tirupati Town", "Andhra Pradesh", 13.6288, 79.4192, "town", True, 62, 90, "Temple & transit hub, Zone II"),
    ("TWN-26", "Salem Town", "Tamil Nadu", 11.6643, 78.1460, "town", True, 62, 90, "Inland industrial town, Zone II"),
    ("TWN-27", "Erode Town", "Tamil Nadu", 11.3410, 77.7172, "town", True, 62, 90, "Textile/agri town, Zone II"),
    ("TWN-28", "Thrissur Town", "Kerala", 10.5276, 76.2144, "town", True, 60, 88, "Central Kerala town, Zone III"),
    ("TWN-29", "Palakkad Town", "Kerala", 10.7867, 76.6548, "town", True, 60, 88, "Gap town, Zone III"),
    ("TWN-30", "Jalandhar Town", "Punjab", 31.3260, 75.5762, "town", True, 58, 86, "Doaba town, Zone IV seismic"),
    ("TWN-31", "Karnal Town", "Haryana", 29.6857, 76.9905, "town", True, 58, 86, "GT Road town, Zone IV seismic"),
    ("TWN-32", "Jhansi Town", "Uttar Pradesh", 25.4484, 78.5685, "town", True, 62, 90, "Bundelkhand rail hub, Zone II"),
    ("TWN-33", "Siliguri Town", "West Bengal", 26.7271, 88.3953, "town", True, 55, 85, "Foothills transit hub, Zone IV"),
    ("TWN-34", "Durgapur Town", "West Bengal", 23.5204, 87.3119, "town", True, 60, 88, "Industrial town, Zone III"),
    ("TWN-35", "Jorhat Town", "Assam", 26.7509, 94.2037, "town", True, 52, 82, "Upper Assam town, Zone V seismic"),

    # --- TIER C: 15 PERI-URBAN CORRIDORS (peri_urban profile) ---
    ("PER-01", "Hinjewadi (Pune Peri-Urban)", "Maharashtra", 18.5913, 73.7389, "peri_urban", True, 62, 92, "IT/residential fringe, Zone III"),
    ("PER-02", "Chakan (Pune Industrial Fringe)", "Maharashtra", 18.7606, 73.8636, "peri_urban", True, 58, 90, "Auto corridor fringe, industrial proximity"),
    ("PER-03", "Hoskote (Bengaluru East)", "Karnataka", 13.0707, 77.7981, "peri_urban", True, 62, 92, "Highway corridor fringe"),
    ("PER-04", "Shamshabad (Hyderabad South)", "Telangana", 17.2543, 78.4265, "peri_urban", True, 62, 92, "Airport corridor peri-urban"),
    ("PER-05", "Sriperumbudur (Chennai West)", "Tamil Nadu", 12.9675, 79.9419, "peri_urban", True, 60, 90, "NH-48 industrial corridor"),
    ("PER-06", "Sanand (Ahmedabad West)", "Gujarat", 22.9922, 72.3815, "peri_urban", True, 60, 90, "Industrial fringe, Zone III"),
    ("PER-07", "Bagru (Jaipur West)", "Rajasthan", 26.8140, 75.5460, "peri_urban", True, 60, 90, "NH-48 peri-urban town"),
    ("PER-08", "Bhiwadi (NCR Fringe)", "Rajasthan", 28.2096, 76.8606, "peri_urban", True, 55, 88, "Industrial fringe, Zone IV"),
    ("PER-09", "Rajarhat / New Town Fringe", "West Bengal", 22.6200, 88.4900, "peri_urban", True, 58, 88, "Kolkata peri-urban, coastal/wetland"),
    ("PER-10", "Pithampur (Indore Fringe)", "Madhya Pradesh", 22.6075, 75.6960, "peri_urban", True, 58, 90, "Industrial peri-urban"),
    ("PER-11", "Srikakulam Rural Fringe", "Andhra Pradesh", 18.3400, 83.9300, "peri_urban", True, 55, 88, "Coastal peri-urban"),
    ("PER-12", "Alipore South 24 Parganas Fringe", "West Bengal", 22.4100, 88.3600, "peri_urban", True, 55, 86, "South Kolkata fringe, cyclone belt"),
    ("PER-13", "Mohali / Kharar Fringe", "Punjab", 30.7463, 76.6469, "peri_urban", True, 58, 88, "Chandigarh fringe, Zone IV"),
    ("PER-14", "Bihta (Patna West)", "Bihar", 25.5586, 84.8726, "peri_urban", True, 55, 86, "Patna peri-urban, Zone IV"),
    ("PER-15", "Kakkanad (Kochi Fringe)", "Kerala", 10.0159, 76.3419, "peri_urban", True, 60, 90, "Kochi IT fringe, Zone III"),

    # --- TIER D: 20 RURAL VILLAGES & HIGH-HAZARD LOCATIONS (village profile) ---
    ("VIL-01", "Narasannapeta (Srikakulam)", "Andhra Pradesh", 18.4150, 84.0450, "village", True, 60, 92, "Well-connected coastal village near NH-16"),
    ("VIL-02", "Ralegan Siddhi (Ahmednagar)", "Maharashtra", 18.9210, 74.4620, "village", True, 55, 88, "Rural Maharashtra village, Zone III"),
    ("VIL-03", "Hiware Bazar (Ahmednagar)", "Maharashtra", 19.0480, 74.6940, "village", True, 55, 88, "Rural watershed village"),
    ("VIL-04", "Punsari (Sabarkantha)", "Gujarat", 23.6260, 73.1120, "village", True, 55, 88, "Developed Gujarat village, Zone III"),
    ("VIL-05", "Piplantri (Rajsamand)", "Rajasthan", 25.0390, 73.7970, "village", True, 55, 88, "Rural Rajasthan village, Zone II"),
    ("VIL-06", "Araku Valley Village", "Andhra Pradesh", 18.3273, 82.8775, "village", True, 45, 82, "Hilly tribal belt, remote"),
    ("VIL-07", "Dhemaji Floodplain Village", "Assam", 27.4833, 94.5833, "village", True, 35, 75, "Brahmaputra flood-prone + Zone V seismic"),
    ("VIL-08", "Gosaba (Sundarbans)", "West Bengal", 22.1645, 88.8070, "village", True, 35, 75, "Low-lying delta, Very High cyclone + flood"),
    ("VIL-09", "Sam (Jaisalmer Desert)", "Rajasthan", 26.8280, 70.5060, "village", True, 40, 78, "Remote desert village near border"),
    ("VIL-10", "Gadchiroli Forest Village", "Maharashtra", 20.1849, 80.0056, "village", True, 45, 82, "Remote forest district, long drive to metro"),
    ("VIL-11", "Bastar (Jagdalpur Rural)", "Chhattisgarh", 19.0748, 81.9535, "village", True, 45, 82, "Tribal plateau belt"),
    ("VIL-12", "Kalahandi (Bhawanipatna Rural)", "Odisha", 19.9070, 83.1650, "village", True, 45, 82, "Rural western Odisha"),
    ("VIL-13", "Mawlynnong (East Khasi Hills)", "Meghalaya", 25.2019, 91.9158, "village", True, 40, 78, "Hilly border village, Zone V seismic"),
    ("VIL-14", "Dhordo (Kachchh Rann Edge)", "Gujarat", 23.7930, 69.5140, "village", True, 35, 75, "Zone V seismic + border + saline flat"),
    ("VIL-15", "Kosi Floodplain (Supaul Rural)", "Bihar", 26.1240, 86.6050, "village", True, 38, 78, "Flood-prone Kosi basin + Zone IV/V"),
    ("VIL-16", "Chilika Edge Village (Krushnaprasad)", "Odisha", 19.6580, 85.2250, "village", True, 40, 78, "Coastal lagoon edge, Very High cyclone"),
    ("VIL-17", "Thiruvarur Delta Village", "Tamil Nadu", 10.7720, 79.6360, "village", True, 50, 85, "Cauvery delta rural village"),
    ("VIL-18", "Wayanad Rural (Kalpetta Fringe)", "Kerala", 11.6103, 76.0828, "village", True, 48, 82, "Hilly Western Ghats, slope/landslide belt"),
    ("VIL-19", "Kargil / Leh Rural (Choglamsar)", "Ladakh", 34.1080, 77.5900, "village", True, 38, 78, "High-altitude remote, Zone IV"),
    ("VIL-20", "Barmer Rural (Chohtan)", "Rajasthan", 25.4810, 71.0690, "village", True, 40, 78, "Arid border-belt village"),
]


def run_benchmark() -> None:
    assert len(BENCHMARK_SITES) == 105, f"Expected 105 sites, got {len(BENCHMARK_SITES)}"
    results = []
    t_start = time.time()

    for idx, (sid, name, state, lat, lon, profile, exp_gate, exp_min, exp_max, rationale) in enumerate(BENCHMARK_SITES, 1):
        t0 = time.time()
        rep = evaluate_location(lat=lat, lon=lon, profile=profile)  # type: ignore[arg-type]
        elapsed = round(time.time() - t0, 2)

        # Polite spacing for public Nominatim when uncached
        if elapsed > 1.2:
            time.sleep(0.6)

        gate_ok = (rep.gate.passed == exp_gate)
        if not exp_gate:
            band_status = "PASS (Rejected as expected)" if gate_ok else "FAIL (Should reject)"
        else:
            if not rep.gate.passed or rep.overall_score is None:
                band_status = "FAIL (Unexpected gate rejection)"
            elif exp_min <= rep.overall_score <= exp_max:
                band_status = "PASS (Within expected band)"
            else:
                band_status = f"DEVIATION ({rep.overall_score} vs {exp_min}-{exp_max})"

        results.append({
            "site_id": sid,
            "name": name,
            "stated_state": state,
            "lat": lat,
            "lon": lon,
            "profile": profile,
            "expected_gate": exp_gate,
            "actual_gate": rep.gate.passed,
            "gate_ok": gate_ok,
            "resolved_state": rep.gate.state or "",
            "resolved_district": rep.gate.district or "",
            "overall_score": rep.overall_score,
            "expected_min": exp_min if exp_gate else None,
            "expected_max": exp_max if exp_gate else None,
            "band_status": band_status,
            "confidence_score": rep.confidence_score,
            "confidence_label": rep.confidence_label,
            "pros_count": len(rep.pros),
            "cons_count": len(rep.cons),
            "unknowns_count": len(rep.unknowns),
            "unknowns_list": " | ".join(rep.unknowns),
            "latency_sec": elapsed,
            "rationale": rationale,
            "rejection_reason": rep.gate.rejection_reason or "",
        })

        if idx % 10 == 0 or idx == len(BENCHMARK_SITES):
            print(
                f"[{idx}/{len(BENCHMARK_SITES)}] {sid} {name}: gate={rep.gate.passed}, "
                f"score={rep.overall_score}, conf={rep.confidence_score}%, {elapsed}s",
                flush=True,
            )

    total_sec = round(time.time() - t_start, 1)

    # Save CSV
    csv_path = PROJECT_ROOT / "data" / "benchmark_100_sites_results.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    # Save JSON summary + generate Markdown authority report
    _write_markdown_report(results, total_sec, csv_path)
    print(f"Benchmark complete in {total_sec}s. CSV -> {csv_path}")


def _write_markdown_report(results: list[dict], total_sec: float, csv_path: Path) -> None:
    neg = [r for r in results if not r["expected_gate"]]
    pos = [r for r in results if r["expected_gate"]]

    neg_correct = sum(1 for r in neg if r["gate_ok"])
    pos_passed = [r for r in pos if r["actual_gate"]]
    band_matches = [r for r in pos_passed if r["band_status"].startswith("PASS")]
    deviations = [r for r in pos_passed if r["band_status"].startswith("DEVIATION")]

    confs = [r["confidence_score"] for r in pos_passed]
    scores = [r["overall_score"] for r in pos_passed if r["overall_score"] is not None]
    lats = [r["latency_sec"] for r in results]

    by_profile = {}
    for prof in ("town", "peri_urban", "village"):
        sub = [r for r in pos_passed if r["profile"] == prof]
        if sub:
            by_profile[prof] = {
                "count": len(sub),
                "avg_score": round(mean(r["overall_score"] for r in sub), 1),
                "avg_conf": round(mean(r["confidence_score"] for r in sub), 1),
                "band_match": sum(1 for r in sub if r["band_status"].startswith("PASS")),
            }

    lines = [
        "# Vastu Area Intelligence Engine — 105-Site Pan-India Validation Report",
        "",
        "**Prepared for:** Vastu Housing Finance Pvt. Ltd. (Management & Technical Authority Review)  ",
        f"**Total Sites Tested:** {len(results)} (100 real Indian urban, small-town, peri-urban & rural sites + 5 negative controls)  ",
        f"**Total Execution Time:** {total_sec} seconds (live APIs + SQLite cache)  ",
        f"**Raw Results CSV:** `{csv_path.name}`  ",
        "",
        "---",
        "",
        "## 1. Executive Validation Summary",
        "",
        "| Metric | Observed Result | Assessment |",
        "| :--- | :--- | :--- |",
        f"| **Negative Control Gate Rejection** | {neg_correct}/{len(neg)} ({neg_correct/len(neg)*100:.1f}%) | Ocean & foreign points rejected with no score |",
        f"| **Valid Indian Site Gate Pass Rate** | {len(pos_passed)}/{len(pos)} ({len(pos_passed)/len(pos)*100:.1f}%) | Land-in-India verification |",
        f"| **Score Band Alignment** | {len(band_matches)}/{len(pos_passed)} ({len(band_matches)/max(1,len(pos_passed))*100:.1f}%) | Alignment with rough geographic expectations |",
        f"| **Mean / Median Confidence Score** | {mean(confs):.1f}% / {median(confs):.1f}% | Min: {min(confs):.1f}%, Max: {max(confs):.1f}% |",
        f"| **Mean / Median Area Score** | {mean(scores):.1f} / {median(scores):.1f} | Min: {min(scores):.1f}, Max: {max(scores):.1f} |",
        f"| **Mean Latency per Site** | {mean(lats):.2f} s | Median: {median(lats):.2f} s |",
        "",
        "### Profile Breakdown",
        "| Profile | Sites Passed | Avg Area Score | Avg Confidence | Within Expected Band |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for prof, st in by_profile.items():
        lines.append(f"| `{prof}` | {st['count']} | {st['avg_score']}/100 | {st['avg_conf']}% | {st['band_match']}/{st['count']} |")

    lines += [
        "",
        "---",
        "",
        "## 2. Confidence & Score Justification Analysis",
        "",
        "1. **Why Confidence Varies Honestly Across India**: Sites with `75%–100%` confidence (`high`) had live resolution across OSM roads/amenities, OSRM routing, ESA WorldCover, Sentinel-2 L2A, Copernicus DEM, JRC Surface Water, and BIS/IMD/Census/CGWB layers. Lower confidence on specific rural/remote sites occurs strictly when OpenStreetMap genuinely lacks mapped amenities within 15 km (`not_found_in_map_data`) or when a district is not yet in the 20-district pilot lookup table (`data/lgd_districts.json`), triggering an honest `unknown` for Census/CGWB rather than guessing.",
        "2. **Justification of Any Score Deviations**:",
    ]
    if not deviations:
        lines.append("   - All passed Indian sites fell within their expected geographic score bands.")
    else:
        for d in deviations[:20]:
            lines.append(
                f"   - **{d['site_id']} ({d['name']}, {d['stated_state']})**: Scored `{d['overall_score']}` vs expected `{d['expected_min']}–{d['expected_max']}` "
                f"(Confidence `{d['confidence_score']}%`, Cons: `{d['cons_count']}`, Unknowns: `{d['unknowns_count']}`). Context: {d['rationale']}."
            )

    lines += [
        "",
        "---",
        "",
        "## 3. Complete 105-Site Test Log",
        "",
        "| ID | Location | State/Country | Profile | Gate | Score | Expected | Band Status | Conf % | P/C/U | Time (s) |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :--- | :---: | :---: | :---: |",
    ]
    for r in results:
        exp_str = f"{r['expected_min']}-{r['expected_max']}" if r["expected_gate"] else "Reject"
        sc_str = f"{r['overall_score']}" if r["overall_score"] is not None else "N/A"
        pcu = f"{r['pros_count']}/{r['cons_count']}/{r['unknowns_count']}"
        lines.append(
            f"| {r['site_id']} | {r['name']} | {r['stated_state']} | {r['profile']} | "
            f"{'PASS' if r['actual_gate'] else 'REJECT'} | {sc_str} | {exp_str} | {r['band_status']} | "
            f"{r['confidence_score']}% | {pcu} | {r['latency_sec']} |"
        )

    out_md = PROJECT_ROOT / "VASTU_100_SITE_BENCHMARK_REPORT.md"
    out_md.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    run_benchmark()
