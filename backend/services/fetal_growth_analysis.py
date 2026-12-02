from collections import defaultdict
from typing import Dict, Iterable, List, Optional


def _identity(row: Dict) -> tuple:
    return tuple(row.get(key) for key in ("patient_id", "pregnancy_id", "fetus_id"))


def _scan_key(row: Dict):
    if row.get("scan_id") is not None:
        return ("scan", str(row["scan_id"]))
    if row.get("examination_date") and row.get("gestational_decimal") is not None:
        return ("date_ga", row["examination_date"], round(float(row["gestational_decimal"]), 5))
    if row.get("document_id") is not None:
        return ("document", str(row["document_id"]))
    if row.get("examination_date"):
        return ("date", row["examination_date"])
    if row.get("gestational_decimal") is not None:
        return ("ga", round(float(row["gestational_decimal"]), 5))
    return None


def _chronological(rows: List[Dict]) -> List[Dict]:
    if rows and all(row.get("examination_date") for row in rows):
        return sorted(rows, key=lambda row: (row.get("examination_date"), row.get("gestational_decimal") or 999, row.get("id") or 0))
    if any(row.get("gestational_decimal") is not None for row in rows):
        return sorted(rows, key=lambda row: (row.get("gestational_decimal") if row.get("gestational_decimal") is not None else 999, row.get("examination_date") or "", row.get("id") or 0))
    return sorted(rows, key=lambda row: (row.get("examination_date") or "", row.get("id") or 0))


def _confirmed_rows(measurements: Iterable[Dict]) -> List[Dict]:
    rows = [
        dict(row) for row in measurements
        if row.get("review_status") == "confirmed" and row.get("numerical_value") is not None
    ]
    if len({_identity(row) for row in rows}) > 1:
        return []

    by_scan = defaultdict(list)
    for row in rows:
        key = _scan_key(row)
        if key is not None:
            by_scan[(row.get("measurement_name"), key)].append(row)

    unique_rows = []
    for scan_rows in by_scan.values():
        values = {row["numerical_value"] for row in scan_rows}
        # Conflicting values for the same measurement and scan are ambiguous.
        if len(values) != 1:
            continue
        unique_rows.append(max(scan_rows, key=lambda row: row.get("id") or 0))
    return unique_rows


def _sources(rows: Iterable[Dict]) -> List[Dict]:
    source_map = {}
    for row in rows:
        key = (row.get("document_id"), row.get("source_page"), row.get("source_filename"))
        if not any(key):
            continue
        source_map[key] = {
            "document_id": row.get("document_id"),
            "filename": row.get("source_filename"),
            "page": row.get("source_page"),
        }
    return sorted(source_map.values(), key=lambda item: (item.get("document_id") or 0, item.get("page") or 0))


def _gestational_label(row: Dict) -> str:
    weeks = row.get("gestational_weeks")
    days = row.get("gestational_days")
    if weeks is not None:
        return f"at {weeks} weeks and {days or 0} days"
    if row.get("examination_date"):
        return f"on {row['examination_date']}"
    return "at an undated examination"


def calculate_changes(measurements: Iterable[Dict]) -> Dict:
    rows = _confirmed_rows(measurements)
    by_name = defaultdict(list)
    for row in rows:
        by_name[row["measurement_name"]].append(row)
    by_name = {name: _chronological(values) for name, values in by_name.items()}

    changes = {}
    pair_names = {
        "EFW": "weight_change_g",
        "HC": "hc_change_mm",
        "AC": "ac_change_mm",
        "FL": "fl_change_mm",
        "FHR": "fhr_change_bpm",
    }
    for name, key in pair_names.items():
        observations = by_name.get(name, [])
        if len(observations) >= 2:
            first, last = observations[-2], observations[-1]
            changes[key] = round(last["numerical_value"] - first["numerical_value"], 2)

    efw = by_name.get("EFW", [])
    growth_velocity = None
    weight_percent_change = None
    if len(efw) >= 2:
        first, last = efw[-2], efw[-1]
        first_ga = first.get("gestational_decimal")
        last_ga = last.get("gestational_decimal")
        if first_ga is not None and last_ga is not None and last_ga > first_ga:
            growth_velocity = round((last["numerical_value"] - first["numerical_value"]) / (last_ga - first_ga), 2)
        if first["numerical_value"] != 0:
            weight_percent_change = round(
                (last["numerical_value"] - first["numerical_value"]) / first["numerical_value"] * 100,
                2,
            )

    percentile_rows = [row for row in efw if row.get("reported_percentile") is not None]
    percentile_change = None
    if len(percentile_rows) >= 2:
        percentile_change = round(percentile_rows[-1]["reported_percentile"] - percentile_rows[-2]["reported_percentile"], 2)

    availability = sorted({
        int(row["gestational_decimal"])
        for row in rows
        if row.get("gestational_decimal") is not None and 10 <= row["gestational_decimal"] <= 40
    })
    missing_weeks = list(range(availability[0], availability[-1] + 1)) if availability else []
    missing_weeks = [week for week in missing_weeks if week not in availability]
    timeline_rows = [row for row in rows if row.get("gestational_decimal") is not None]
    latest_gestational_age = _chronological(timeline_rows)[-1].get("gestational_decimal") if timeline_rows else None

    def latest(name: str) -> Optional[Dict]:
        observations = by_name.get(name, [])
        return observations[-1] if observations else None

    heart_rates = [row["numerical_value"] for row in by_name.get("FHR", [])]
    return {
        "gestational_age_decimal": latest("EFW").get("gestational_decimal") if latest("EFW") else latest_gestational_age,
        "growth_velocity_g_per_week": growth_velocity,
        "weight_percent_change": weight_percent_change,
        "reported_percentile_change": percentile_change,
        "heart_rate_min_bpm": min(heart_rates) if heart_rates else None,
        "heart_rate_max_bpm": max(heart_rates) if heart_rates else None,
        "measurement_availability_weeks": availability,
        "missing_weeks": missing_weeks,
        "changes": changes,
        "latest": {
            name: latest(name)
            for name in ("EFW", "FHR", "AFI", "HC", "AC", "FL", "BPD", "CRL")
        },
    }


def build_descriptions(measurements: Iterable[Dict], findings: Iterable[Dict]) -> List[Dict]:
    all_rows = [dict(row) for row in measurements]
    finding_rows = list(findings)
    confirmed = _confirmed_rows(all_rows)
    descriptions = []
    efw = _chronological([
        row for row in confirmed
        if row["measurement_name"] == "EFW" and row.get("numerical_value") is not None
    ])

    if len(efw) >= 2:
        first, last = efw[-2], efw[-1]
        percentile_change = ""
        if first.get("reported_percentile") is not None and last.get("reported_percentile") is not None:
            percentile_change = (
                f" The recorded weight percentile changed from {first['reported_percentile']:g} "
                f"to {last['reported_percentile']:g}."
            )
        descriptions.append({
            "section": "growth",
            "text": (
                f"Estimated fetal weight changed from {first['numerical_value']:g} {first['unit']} "
                f"{_gestational_label(first)} to {last['numerical_value']:g} {last['unit']} "
                f"{_gestational_label(last)}."
                + percentile_change
            ),
            "source_pages": sorted({row["source_page"] for row in (first, last) if row.get("source_page")}),
            "sources": _sources((first, last)),
        })
    elif not any(row["measurement_name"] == "EFW" for row in all_rows):
        descriptions.append({
            "section": "growth",
            "text": "No estimated fetal weight measurements were extracted.",
            "source_pages": [],
            "sources": [],
        })
    elif not efw:
        descriptions.append({
            "section": "growth",
            "text": "Estimated fetal weight was extracted but is not confirmed; growth change was not calculated.",
            "source_pages": sorted({row["source_page"] for row in all_rows if row.get("measurement_name") == "EFW" and row.get("source_page")}),
            "sources": _sources(row for row in all_rows if row.get("measurement_name") == "EFW"),
        })

    for finding in finding_rows:
        descriptions.append({
            "section": finding["finding_type"],
            "text": finding["finding_text"],
            "source_pages": [finding["source_page"]] if finding.get("source_page") else [],
            "sources": [{
                "document_id": finding.get("document_id"),
                "filename": finding.get("source_filename"),
                "page": finding.get("source_page"),
            }] if finding.get("document_id") or finding.get("source_page") else [],
        })

    return descriptions
