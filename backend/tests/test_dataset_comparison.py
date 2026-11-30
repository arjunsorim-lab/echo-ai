import pytest
from fetal_ai.dataset_comparison import COMPARISON_CATEGORIES, compare_datasets


def test_compare_datasets_all_categories():
    baseline = [
        {"name": "RV/LV width ratio", "value": 1.0},
        {"name": "RV/LV width ratio", "value": 1.2},
        {"name": "LV length", "value": 20.0},
        {"name": "Mitral valve diameter", "value": 5.0},
        {"name": "Aortic arch diameter", "value": 4.0},
    ]
    candidate = [
        {"name": "RV/LV width ratio", "value": 1.21},
        {"name": "LV length", "value": 22.0},
        {"name": "Mitral valve diameter", "value": 5.5},
        {"name": "Aortic arch diameter", "value": 4.4},
    ]
    report = compare_datasets(baseline, candidate)
    assert set(report["categories"].keys()) == set(COMPARISON_CATEGORIES.keys())

    rv_lv = report["categories"]["chamber_ratios"]["RV/LV width ratio"]
    assert rv_lv["baseline"]["count"] == 2
    assert rv_lv["baseline"]["mean"] == 1.1
    assert rv_lv["candidate"]["count"] == 1
    assert rv_lv["mean_diff"] == 0.11
    assert rv_lv["relative_diff_pct"] == 10.0

    lv_len = report["categories"]["ventricular_dimensions"]["LV length"]
    assert lv_len["mean_diff"] == 2.0

    mv = report["categories"]["valve_diameters"]["Mitral valve diameter"]
    assert mv["mean_diff"] == 0.5

    ao = report["categories"]["vessel_diameters"]["Aortic arch diameter"]
    assert ao["mean_diff"] == 0.4


def test_compare_datasets_rejects_unknown_category():
    with pytest.raises(ValueError, match="Unsupported comparison categories"):
        compare_datasets([], [], categories=["unknown_category"])
