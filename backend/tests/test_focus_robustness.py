import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from fetal_ai.validate_focus_robustness import (
    _save_graph,
    mask_scores,
    prediction_quality,
    prepare_variant,
    restore_mask,
)


class FocusRobustnessTests(unittest.TestCase):
    def test_preprocessing_variants_preserve_expected_model_shapes(self):
        pixels = np.arange(48 * 80, dtype=np.float32).reshape(48, 80)
        expected = {
            "production_letterbox": (384, 384),
            "letterbox_256": (256, 256),
            "letterbox_512": (512, 512),
            "stretch_384": (384, 384),
            "zscore_letterbox_384": (384, 384),
            "png_roundtrip": (384, 384),
            "jpeg_q95": (384, 384),
            "jpeg_q80": (384, 384),
        }
        for variant, shape in expected.items():
            with self.subTest(variant=variant):
                tensor_image, bounds = prepare_variant(pixels, variant)
                self.assertEqual(tensor_image.shape, shape)
                self.assertTrue(np.isfinite(tensor_image).all())
                self.assertEqual(len(bounds), 4)

    def test_restored_mask_returns_to_original_coordinate_size(self):
        model_mask = np.zeros((20, 20), dtype=np.uint8)
        model_mask[5:15, 4:16] = 1
        restored = restore_mask(model_mask, (0, 5, 20, 10), (40, 20))
        self.assertEqual(restored.shape, (20, 40))
        self.assertEqual(restored.dtype, np.bool_)
        self.assertTrue(restored.any())
        self.assertFalse(restored[:, 0].any())

    def test_mask_inverse_transform_matches_production_floor_index_mapping(self):
        model_mask = np.zeros((4, 4), dtype=np.uint8)
        model_mask[:, 1] = 1
        restored = restore_mask(model_mask, (1, 0, 2, 4), (8, 4))
        expected = np.zeros((4, 8), dtype=bool)
        expected[:, :4] = True
        np.testing.assert_array_equal(restored, expected)

    def test_quality_rejects_edge_touching_or_uncontained_prediction(self):
        thorax = np.zeros((20, 20), dtype=bool)
        thorax[2:18, 2:18] = True
        heart = np.zeros_like(thorax)
        heart[4:8, 4:8] = True
        self.assertTrue(prediction_quality(heart, thorax)["eligible"])

        heart[0, 1] = True
        self.assertFalse(prediction_quality(heart, thorax)["eligible"])
        self.assertTrue(any("edge" in flag for flag in prediction_quality(heart, thorax)["flags"]))

    def test_mask_metrics_use_intersection_and_union(self):
        truth = np.zeros((10, 10), dtype=bool)
        truth[2:6, 2:6] = True
        self.assertEqual(mask_scores(truth, truth), (1.0, 1.0))
        empty = np.zeros_like(truth)
        self.assertEqual(mask_scores(empty, empty), (1.0, 1.0))

    def test_graph_export_marks_unavailable_ratio_error_as_missing(self):
        summary = {
            "production": {
                "heart_dice_mean": 0.9, "thorax_dice_mean": 0.93,
                "quality_coverage": 1.0,
                "ratio_mae_percentage_points_on_quality_eligible_cases": 2.5,
            },
            "rejected": {
                "heart_dice_mean": 0.7, "thorax_dice_mean": 0.8,
                "quality_coverage": 0.0,
                "ratio_mae_percentage_points_on_quality_eligible_cases": None,
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            _save_graph(summary, directory)
            output = Path(directory) / "focus-robustness-summary.svg"
            root = ET.parse(output).getroot()
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
            with open(output, encoding="utf-8") as stream:
                self.assertIn("No QC-eligible cases", stream.read())


if __name__ == "__main__":
    unittest.main()
