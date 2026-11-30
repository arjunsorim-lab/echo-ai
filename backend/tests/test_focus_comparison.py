import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from fetal_ai.focus_comparison import compare_panel


class FocusComparisonTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        (root / 'example_output').mkdir()
        with (root / 'example_output' / 'focus_reference.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=['split', 'heart_outside_fraction', 'cardiothoracic_area_percent'])
            writer.writeheader()
            writer.writerows([
                {'split': 'testing', 'heart_outside_fraction': 0, 'cardiothoracic_area_percent': 20},
                {'split': 'testing', 'heart_outside_fraction': 0, 'cardiothoracic_area_percent': 30},
            ])
        (root / 'example_output' / 'model_metrics.json').write_text(json.dumps({'test_images': 2}))
        self.root = root

    def tearDown(self):
        self.folder.cleanup()

    def call_with_masks(self, heart, thorax, spacing=None):
        image = Image.fromarray(np.zeros((40, 40), dtype=np.uint8))
        with patch('fetal_ai.focus_comparison.load_model', return_value=object()), \
             patch('fetal_ai.focus_comparison.predict', return_value=[heart, thorax]):
            return compare_panel(np.asarray(image), self.root, spacing)

    def test_valid_same_frame_ratio_and_calibrated_areas(self):
        thorax = np.zeros((40, 40), dtype=bool); thorax[5:35, 5:35] = True
        heart = np.zeros((40, 40), dtype=bool); heart[15:25, 15:25] = True
        result = self.call_with_masks(heart, thorax, [0.5, 0.25])
        self.assertEqual(result['cardiothoracic_area_ratio'], 100 / 900)
        self.assertAlmostEqual(result['calibrated_areas']['cardiac_area_mm2'], 12.5)
        self.assertAlmostEqual(result['calibrated_areas']['thoracic_area_mm2'], 112.5)
        self.assertEqual(result['reference']['n'], 2)
        self.assertEqual(result['developer_diagnostics']['cardiac_area_pixels'], 100)
        self.assertEqual(set(result['diagnostics']), {
            'original_panel', 'preprocessed_panel', 'predicted_mask', 'overlay',
            'text_cleanup', 'preprocessing',
        })

    def test_edge_clipped_masks_withhold_ratio(self):
        thorax = np.zeros((40, 40), dtype=bool); thorax[0:35, 5:35] = True
        heart = np.zeros((40, 40), dtype=bool); heart[15:25, 15:25] = True
        result = self.call_with_masks(heart, thorax)
        self.assertIsNone(result['cardiothoracic_area_ratio'])
        self.assertIsNone(result['research_candidate_ratio'])
        self.assertIn('touches the panel edge', result['flags'][0])
        self.assertIsNone(result['calibrated_areas'])


if __name__ == '__main__':
    unittest.main()
