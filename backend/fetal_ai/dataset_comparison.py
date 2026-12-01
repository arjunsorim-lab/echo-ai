"""Reusable dataset comparison interface for fetal cardiac biometric categories."""
from __future__ import annotations

import json
import math
import statistics
from typing import Any, Iterable, Mapping

COMPARISON_CATEGORIES: dict[str, tuple[str, ...]] = {
    "chamber_ratios": (
        "RV/LV width ratio",
        "LA/RA area ratio",
        "LV/RV area ratio",
        "LV/RV length ratio",
    ),
    "ventricular_dimensions": (
        "Left ventricular length",
        "Right ventricular length",
        "LV width",
        "RV width",
        "IVS thickness",
    ),
    "valve_diameters": (
        "Mitral annulus",
        "Tricuspid annulus",
        "Aortic valve diameter",
        "Pulmonary valve diameter",
    ),
    "vessel_diameters": (
        "Aortic arch diameter",
        "Ductal arch diameter",
        "Pulmonary artery diameter",
        "Ascending aorta diameter",
    ),
}


def _comparable_groups(records, metric_name):
    groups = {}
    fields = ('unit', 'cardiac_phase', 'gestational_context', 'measurement_definition',
              'calibration_context', 'provenance', 'anatomical_view')
    required_unit = 'ratio' if metric_name.endswith(' ratio') else 'mm'
    for row in records:
        if row.get('name') != metric_name or row.get('unit') != required_unit:
            continue
        if any(not row.get(field) for field in fields) or row['cardiac_phase'] == 'unknown':
            continue
        raw = row.get('value')
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or raw <= 0:
            continue
        key = json.dumps({field: row[field] for field in fields}, sort_keys=True)
        groups.setdefault(key, []).append(float(raw))
    return groups


def _summarize(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "mean": None, "std": None, "median": None, "min": None, "max": None}
    return {
        "count": len(values),
        "mean": round(statistics.fmean(values), 4),
        "std": round(statistics.stdev(values), 4) if len(values) > 1 else None,
        "median": round(statistics.median(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def compare_datasets(
    baseline_records: Iterable[Mapping[str, Any]],
    candidate_records: Iterable[Mapping[str, Any]],
    categories: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Compare baseline and candidate datasets across fetal cardiac metric categories."""
    baseline_list = list(baseline_records)
    candidate_list = list(candidate_records)
    selected = list(categories) if categories is not None else list(COMPARISON_CATEGORIES.keys())
    unknown = [cat for cat in selected if cat not in COMPARISON_CATEGORIES]
    if unknown:
        raise ValueError(f"Unsupported comparison categories: {', '.join(unknown)}")

    report: dict[str, Any] = {"categories": {}}
    for category in selected:
        metrics_report: dict[str, Any] = {}
        for metric_name in COMPARISON_CATEGORIES[category]:
            baseline = _comparable_groups(baseline_list, metric_name)
            candidate = _comparable_groups(candidate_list, metric_name)
            comparisons = []
            for key in sorted(baseline.keys() & candidate.keys()):
                base_summary = _summarize(baseline[key])
                cand_summary = _summarize(candidate[key])
                mean = statistics.fmean(baseline[key])
                difference = statistics.fmean(candidate[key]) - mean
                comparisons.append({
                    "context": json.loads(key),
                    "baseline": base_summary, "candidate": cand_summary,
                    "mean_diff": round(difference, 4),
                    "relative_diff_pct": round(100 * difference / mean, 2),
                })
            metrics_report[metric_name] = {
                "comparisons": comparisons,
                **(comparisons[0] if len(comparisons) == 1 else {
                    "baseline": _summarize([]), "candidate": _summarize([]),
                    "mean_diff": None, "relative_diff_pct": None,
                }),
            }
        report["categories"][category] = metrics_report
    return report
