import unittest
from fetal_ai.dataset_comparison import COMPARISON_CATEGORIES, compare_datasets


class DatasetComparisonTests(unittest.TestCase):
    def test_compare_datasets_all_categories(self):
        baseline = [
            {"name": "RV/LV width ratio", "value": 1.0},
            {"name": "RV/LV width ratio", "value": 1.2},
            {"name": "Left ventricular length", "value": 20.0},
            {"name": "Mitral annulus", "value": 5.0},
            {"name": "Aortic arch diameter", "value": 4.0},
        ]
        candidate = [
            {"name": "RV/LV width ratio", "value": 1.21},
            {"name": "Left ventricular length", "value": 22.0},
            {"name": "Mitral annulus", "value": 5.5},
            {"name": "Aortic arch diameter", "value": 4.4},
        ]
        for row in baseline + candidate:
            row.update(unit='ratio' if row['name'].endswith('ratio') else 'mm',
                       cardiac_phase='diastole', gestational_context='20 weeks',
                       measurement_definition='protocol A', calibration_context='protocol calibrated',
                       provenance='expert annotation', anatomical_view='fixture view')
        report = compare_datasets(baseline, candidate)
        candidate[0]['cardiac_phase'] = 'systole'
        mismatched = compare_datasets(baseline, candidate)
        assert mismatched['categories']['chamber_ratios']['RV/LV width ratio']['comparisons'] == []
        assert set(report["categories"].keys()) == set(COMPARISON_CATEGORIES.keys())

        rv_lv = report["categories"]["chamber_ratios"]["RV/LV width ratio"]
        assert rv_lv["baseline"]["count"] == 2
        assert rv_lv["baseline"]["mean"] == 1.1
        assert rv_lv["candidate"]["count"] == 1
        assert rv_lv["mean_diff"] == 0.11
        assert rv_lv["relative_diff_pct"] == 10.0

        lv_len = report["categories"]["ventricular_dimensions"]["Left ventricular length"]
        assert lv_len["mean_diff"] == 2.0

        mv = report["categories"]["valve_diameters"]["Mitral annulus"]
        assert mv["mean_diff"] == 0.5

        ao = report["categories"]["vessel_diameters"]["Aortic arch diameter"]
        assert ao["mean_diff"] == 0.4


    def test_compare_datasets_rejects_unknown_category(self):
        with self.assertRaisesRegex(ValueError, "Unsupported comparison categories"):
            compare_datasets([], [], categories=["unknown_category"])
