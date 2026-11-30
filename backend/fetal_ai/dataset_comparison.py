"""Reusable dataset comparison interface for fetal cardiac biometric categories."""
from __future__ import annotations

import math
import statistics
from typing import Any, Iterable, Mapping

COMPARISON_CATEGORIES: dict[str, tuple[str, ...]] = {
    "chamber_ratios": (
        "RV/LV width ratio",
        "RA/LA area ratio",
        "RV/LV area ratio",
        "LV/RV length ratio",
    ),
    "ventricular_dimensions": (
        "LV length",
        "RV length",
        "LV width",
        "RV width",
        "IVS thickness",
    ),
    "valve_diameters": (
        "Mitral valve diameter",
        "Tricuspid valve diameter",
        "Aortic valve diameter",
        "Pulmonary valve diameter",
    ),
    "vessel_diameters": (
        "Aortic arch diameter",
        "Ductal arch diameter",
        "Main pulmonary artery diameter",
        "Ascending aorta diameter",
    ),
}


def _extract_finite_values(
    records: Iterable[Mapping[str, Any]],
    metric_name: str,
) -> list[float]:
    values: list[float] = []
    for record in records:
        if record.get("name") != metric_name:
            continue
        raw = record.get("value")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        value = float(raw)
        if math.isfinite(value) and value > 0:
            values.append(value)
    return values


def _summarize(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "mean": None, "std": None, "median": None, "min": None, "max": None}
    return {
        "count": len(values),
        "mean": round(statistics.fmean(values), 4),
        "std": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0,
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
            base_vals = _extract_finite_values(baseline_list, metric_name)
            cand_vals = _extract_finite_values(candidate_list, metric_name)
            base_summary = _summarize(base_vals)
            cand_summary = _summarize(cand_vals)
            mean_diff = None
            relative_diff_pct = None
            if base_summary["mean"] is not None and cand_summary["mean"] is not None:
                mean_diff = round(cand_summary["mean"] - base_summary["mean"], 4)
                relative_diff_pct = round((mean_diff / base_summary["mean"]) * 100.0, 2)
            metrics_report[metric_name] = {
                "baseline": base_summary,
                "candidate": cand_summary,
                "mean_diff": mean_diff,
                "relative_diff_pct": relative_diff_pct,
            }
        report["categories"][category] = metrics_report
    return report
