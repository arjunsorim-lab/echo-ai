from collections import defaultdict
from datetime import date
from math import isfinite
from typing import Dict, Iterable, List, Optional


CANONICAL_UNITS = {
    "EFW": {"g"},
    "FHR": {"bpm"},
    "AFI": {"mm"},
    "MVP": {"mm"},
    "BPD": {"mm"},
    "HC": {"mm"},
    "AC": {"mm"},
    "FL": {"mm"},
    "CRL": {"mm"},
    "middle_cerebral_artery_PSV": {"cm/s"},
    "left_ventricle_mm": {"mm"},
    "right_ventricle_mm": {"mm"},
    "left_atrium_mm": {"mm"},
    "right_atrium_mm": {"mm"},
    "interventricular_septum_mm": {"mm"},
    "aortic_root_mm": {"mm"},
    "pulmonary_artery_mm": {"mm"},
    "cardiac_axis_degrees": {"deg"},
    "cardiothoracic_ratio": {"%"},
}


def _identity(row: Dict) -> tuple:
    return tuple(row.get(key) for key in ("patient_id", "pregnancy_id", "fetus_id"))


def examination_key(row: Dict) -> Optional[str]:
    """Return a stable key for one documented examination, without guessing across files."""
    scan_id = row.get("scan_id")
    if row.get("examination_date"):
        dated_key = f"date:{row['examination_date']}"
        return f"scan:{scan_id}:{dated_key}" if scan_id is not None else dated_key
    if row.get("document_id") is not None:
        return f"document:{row['document_id']}"
    if scan_id is not None:
        return f"scan:{scan_id}"
    if row.get("gestational_decimal") is not None:
        return f"ga:{float(row['gestational_decimal']):.5f}"
    return None


def _scan_key(row: Dict):
    return examination_key(row)


def _chronological(rows: List[Dict]) -> List[Dict]:
    def sort_key(row):
        exam_date = row.get("examination_date")
        gestation = row.get("gestational_decimal")
        return (
            0 if exam_date else 1,
            exam_date or "",
            float(gestation) if gestation is not None else 999,
            row.get("id") or 0,
        )

    return sorted(rows, key=sort_key)


def _confirmed_rows(measurements: Iterable[Dict]) -> List[Dict]:
    rows = [
        dict(row) for row in measurements
        if row.get("review_status") == "confirmed"
        and row.get("numerical_value") is not None
        and isfinite(float(row["numerical_value"]))
        and float(row["numerical_value"]) > 0
        and (
            row.get("measurement_name") not in CANONICAL_UNITS
            or row.get("unit") in CANONICAL_UNITS[row.get("measurement_name")]
        )
    ]
    for row in rows:
        percentile = row.get("reported_percentile")
        if percentile is not None and (not isfinite(float(percentile)) or not 0 <= float(percentile) <= 100):
            row["reported_percentile"] = None
    identities = {_identity(row) for row in rows}
    if len(identities) > 1:
        return []

    by_exam = defaultdict(list)
    for row in rows:
        key = _scan_key(row)
        if key is not None:
            by_exam[(row.get("measurement_name"), key)].append(row)

    unique_rows = []
    for exam_rows in by_exam.values():
        values = {float(row["numerical_value"]) for row in exam_rows}
        # A conflicting value in one examination makes that measure unavailable.
        if len(values) != 1:
            continue
        unique_rows.append(max(exam_rows, key=lambda row: row.get("id") or 0))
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
        return f"at {weeks} weeks and {days} days" if days is not None else f"at {weeks} weeks"
    if row.get("examination_date"):
        return f"on {row['examination_date']}"
    return "at an undated examination"


def _latest_per_exam(rows: List[Dict], selected_examination: Optional[str] = None) -> tuple[Optional[str], Dict[str, Dict]]:
    grouped = defaultdict(list)
    for row in rows:
        if row.get("review_status") == "rejected":
            continue
        expected_units = CANONICAL_UNITS.get(row.get("measurement_name"))
        if expected_units and row.get("unit") not in expected_units:
            continue
        key = examination_key(row)
        if key:
            grouped[key].append(row)
    if selected_examination is not None:
        chosen_key = selected_examination
    else:
        candidates = [(key, _chronological(values)[-1]) for key, values in grouped.items()]
        chosen_key = max(candidates, key=lambda item: (
            item[1].get("examination_date") or "",
            float(item[1].get("gestational_decimal") or -1),
            item[1].get("id") or 0,
        ))[0] if candidates else None
    if chosen_key is None:
        return None, {}

    by_name = defaultdict(list)
    for row in grouped[chosen_key]:
        by_name[row["measurement_name"]].append(row)
    latest = {}
    for name, exam_rows in by_name.items():
        distinct = {(
            row.get("numerical_value"), row.get("unit"), row.get("reported_percentile")
        ) for row in exam_rows}
        if len(distinct) == 1:
            latest[name] = max(exam_rows, key=lambda row: row.get("id") or 0)
    return chosen_key, latest


def _valid_date(value: Optional[str]) -> bool:
    if not value:
        return False
    try:
        date.fromisoformat(str(value))
        return True
    except (ValueError, TypeError):
        return False


def _weight_rate(previous: Dict, current: Dict) -> tuple[Optional[float], Optional[Dict]]:
    dates = [row.get("examination_date") for row in (previous, current)]
    ages = [row.get("gestational_decimal") for row in (previous, current)]
    if not all(_valid_date(value) for value in dates) or any(age is None for age in ages):
        return None, None
    if not all(isfinite(float(age)) for age in ages) or previous.get("unit") != "g" or current.get("unit") != "g":
        return None, None
    date_days = (date.fromisoformat(dates[1]) - date.fromisoformat(dates[0])).days
    gestational_days = round((float(ages[1]) - float(ages[0])) * 7, 2)
    if abs(date_days - gestational_days) > 0.05:
        return None, {"code": "interval_mismatch", "date_interval_days": date_days,
                      "gestational_interval_days": gestational_days}
    bases = {row.get("gestational_age_basis") for row in (previous, current)} - {None, "reported"}
    if len(bases) > 1:
        return None, {"code": "dating_basis_mismatch"}
    if date_days <= 0:
        return None, None
    weight_change = float(current["numerical_value"]) - float(previous["numerical_value"])
    return round(weight_change * 7 / date_days, 2), None


def calculate_changes(
    measurements: Iterable[Dict], selected_examination: Optional[str] = None,
) -> Dict:
    all_rows = [dict(row) for row in measurements]
    rows = _confirmed_rows(all_rows)
    by_name = defaultdict(list)
    for row in rows:
        by_name[row["measurement_name"]].append(row)
    by_name = {name: _chronological(values) for name, values in by_name.items()}

    selected_key, selected_latest = _latest_per_exam(all_rows, selected_examination)
    changes = {}
    pair_names = {
        "EFW": "weight_change_g",
        "HC": "hc_change_mm",
        "AC": "ac_change_mm",
        "FL": "fl_change_mm",
        "BPD": "bpd_change_mm",
        "CRL": "crl_change_mm",
        "FHR": "fhr_change_bpm",
    }
    for name, result_key in pair_names.items():
        observations = by_name.get(name, [])
        if len(observations) >= 2:
            first, last = observations[-2], observations[-1]
            changes[result_key] = round(float(last["numerical_value"]) - float(first["numerical_value"]), 2)

    efw = by_name.get("EFW", [])
    growth_velocity = None
    timing_issue = None
    weight_percent_change = None
    if len(efw) >= 2:
        first, last = efw[-2], efw[-1]
        growth_velocity, timing_issue = _weight_rate(first, last)
        if float(first["numerical_value"]) > 0:
            weight_percent_change = round(
                (float(last["numerical_value"]) - float(first["numerical_value"])) / float(first["numerical_value"]) * 100,
                2,
            )

    percentile_rows = [row for row in efw if row.get("reported_percentile") is not None]
    percentile_change = None
    if len(percentile_rows) >= 2:
        percentile_change = round(float(percentile_rows[-1]["reported_percentile"]) - float(percentile_rows[-2]["reported_percentile"]), 2)

    availability = sorted({
        int(float(row["gestational_decimal"]))
        for row in rows
        if row.get("gestational_decimal") is not None and 10 <= float(row["gestational_decimal"]) <= 40
    })
    availability_by_name = defaultdict(set)
    for row in rows:
        gestation = row.get("gestational_decimal")
        if gestation is not None and 10 <= float(gestation) <= 40:
            availability_by_name[row["measurement_name"]].add(int(float(gestation)))
    availability_by_name = {
        name: sorted(weeks) for name, weeks in availability_by_name.items()
    }
    missing_weeks_by_name = {
        name: [week for week in range(10, 41) if week not in weeks]
        for name, weeks in availability_by_name.items()
    }
    missing_weeks = [week for week in range(10, 41) if week not in availability]
    timeline_rows = [row for row in rows if row.get("gestational_decimal") is not None]
    latest_gestational_age = _chronological(timeline_rows)[-1].get("gestational_decimal") if timeline_rows else None
    previous_key = None
    if selected_key:
        selected_rows = [row for row in all_rows if examination_key(row) == selected_key]
        if selected_rows:
            current_date = max((row.get("examination_date") or "" for row in selected_rows), default="")
            prior = [
                row for row in rows
                if examination_key(row) != selected_key
                and row.get("measurement_name") == "EFW"
                and (not current_date or (row.get("examination_date") or "") < current_date)
            ]
            if prior:
                previous_key = examination_key(_chronological(prior)[-1])

    selected_confirmed = {row["measurement_name"]: row for row in rows if examination_key(row) == selected_key}
    selected_latest.update(selected_confirmed)
    current_rows = [row for row in all_rows if examination_key(row) == selected_key]
    current_date = max((row.get("examination_date") or "" for row in current_rows), default="")
    current_ga = max((float(row.get("gestational_decimal")) for row in current_rows if row.get("gestational_decimal") is not None), default=None)
    comparison = {}
    for name in ("EFW", "HC", "AC", "FL", "BPD", "CRL", "FHR"):
        current = selected_confirmed.get(name)
        if current is None:
            continue
        prior = [
            row for row in by_name.get(name, [])
            if examination_key(row) != selected_key
            and (
                (current_date and row.get("examination_date") and row["examination_date"] < current_date)
                or (not current_date and current_ga is not None and row.get("gestational_decimal") is not None and row["gestational_decimal"] < current_ga)
            )
        ]
        if not prior:
            continue
        previous = _chronological(prior)[-1]
        delta = round(float(current["numerical_value"]) - float(previous["numerical_value"]), 2)
        comparison[name] = {"previous": previous, "current": current, "change": delta}
        if name == "EFW" and previous.get("reported_percentile") is not None and current.get("reported_percentile") is not None:
            comparison[name]["percentile_change"] = round(float(current["reported_percentile"]) - float(previous["reported_percentile"]), 2)
        if name == "EFW":
            rate, issue = _weight_rate(previous, current)
            comparison[name].update(growth_velocity_g_per_week=rate, timing_issue=issue)
    if selected_examination is not None:
        growth_velocity = comparison.get("EFW", {}).get("growth_velocity_g_per_week")
        timing_issue = comparison.get("EFW", {}).get("timing_issue")
    return {
        "selected_examination": selected_key,
        "previous_examination": previous_key,
        "gestational_age_decimal": next(
            (row.get("gestational_decimal") for row in selected_latest.values() if row.get("gestational_decimal") is not None),
            None,
        ) if selected_key is not None else latest_gestational_age,
        "growth_velocity_g_per_week": growth_velocity,
        "timing_issue": timing_issue,
        "weight_percent_change": weight_percent_change,
        "reported_percentile_change": percentile_change,
        "heart_rate_min_bpm": min((float(row["numerical_value"]) for row in by_name.get("FHR", [])), default=None),
        "heart_rate_max_bpm": max((float(row["numerical_value"]) for row in by_name.get("FHR", [])), default=None),
        "measurement_availability_weeks": availability,
        "measurement_availability_by_name": availability_by_name,
        "missing_weeks_by_measurement": missing_weeks_by_name,
        "missing_weeks": missing_weeks,
        "examination_count": len({key for row in all_rows if (key := examination_key(row))}),
        "document_count": len({row.get("document_id") for row in all_rows if row.get("document_id") is not None}),
        "changes": changes,
        "comparison": comparison,
        "latest": {
            name: selected_latest.get(name)
            for name in ("EFW", "FHR", "AFI", "HC", "AC", "FL", "BPD", "CRL")
        },
    }


def build_descriptions(
    measurements: Iterable[Dict], findings: Iterable[Dict],
    selected_examination: Optional[str] = None,
) -> List[Dict]:
    all_rows = [dict(row) for row in measurements]
    finding_rows = [dict(row) for row in findings]
    if selected_examination is not None:
        all_rows = [row for row in all_rows if examination_key(row) == selected_examination]
        finding_rows = [row for row in finding_rows if examination_key(row) == selected_examination]
    confirmed = _confirmed_rows(all_rows)
    descriptions = []
    efw = _chronological([
        row for row in confirmed
        if row["measurement_name"] == "EFW" and row.get("numerical_value") is not None
    ])

    if selected_examination is not None and efw:
        row = efw[-1]
        percentile = (
            f" The report records the {row['reported_percentile']:g}th percentile."
            if row.get("reported_percentile") is not None else ""
        )
        descriptions.append({
            "section": "growth",
            "text": f"Reported estimated fetal weight is {row['numerical_value']:g} {row['unit']} {_gestational_label(row)}." + percentile,
            "source_pages": [row["source_page"]] if row.get("source_page") else [],
            "sources": _sources((row,)),
        })
    elif selected_examination is not None:
        extracted = any(row.get("measurement_name") == "EFW" for row in all_rows)
        text = (
            "Estimated fetal weight was extracted for this examination but is unconfirmed, conflicting, or has an incompatible unit; it is not used in calculations."
            if extracted else "No estimated fetal weight is documented for this examination."
        )
        descriptions.append({"section": "growth", "text": text, "source_pages": [], "sources": []})
    elif len(efw) >= 2:
        first, last = efw[-2], efw[-1]
        percentile_change = ""
        if first.get("reported_percentile") is not None and last.get("reported_percentile") is not None:
            percentile_change = (
                f" The reported weight percentile changed from {first['reported_percentile']:g} "
                f"to {last['reported_percentile']:g}."
            )
        descriptions.append({
            "section": "growth",
            "text": (
                f"Reported estimated fetal weight changed from {first['numerical_value']:g} {first['unit']} "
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
            "text": "Estimated fetal weight was extracted but is unconfirmed, conflicting, or has an incompatible unit; growth change was not calculated.",
            "source_pages": sorted({row["source_page"] for row in all_rows if row.get("measurement_name") == "EFW" and row.get("source_page")} ),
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
                "examination_date": finding.get("examination_date"),
                "review_status": finding.get("review_status", "pending"),
            }] if finding.get("document_id") or finding.get("source_page") else [],
        })

    return descriptions
