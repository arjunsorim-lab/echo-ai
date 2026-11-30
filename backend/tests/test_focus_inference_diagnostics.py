import os
import unittest
from unittest.mock import patch

import torch

from fetal_ai.inference import focus_segmentation


class FixedMaskModel:
    def __init__(self):
        self.input_shape = None

    def __call__(self, image):
        height, width = image.shape[-2:]
        self.input_shape = (height, width)
        logits = torch.full((1, 2, height, width), -10.0)
        logits[:, 0, height // 3:height // 2, width // 3:width // 2] = 10.0
        logits[:, 1, height // 5:4 * height // 5, width // 5:4 * width // 5] = 10.0
        return logits


class FocusInferenceDiagnosticsTests(unittest.TestCase):
    def test_focus_returns_original_input_and_three_processing_views(self):
        image = torch.full((60, 80), 32, dtype=torch.uint8).numpy()
        model = FixedMaskModel()
        with patch.dict(os.environ, {'ECHO_FETAL_FOCUS_MANIFEST': '/unused/spec.json'}), \
             patch('fetal_ai.inference.load_focus', return_value=(model, {
                 'architecture': 'focus-v2', 'version': 'test checkpoint', 'input_size': 384,
             })):
            result = focus_segmentation(image)
        self.assertEqual(result['status'], 'Research inference complete')
        self.assertEqual(set(result['diagnostics']), {
            'original_panel', 'preprocessed_panel', 'predicted_mask', 'overlay',
            'text_cleanup', 'preprocessing',
        })
        self.assertEqual(result['diagnostics']['text_cleanup']['removed_pixels'], 0)
        self.assertEqual(model.input_shape, (384, 384))
        self.assertIn('384×384', result['diagnostics']['preprocessing'])
        self.assertIsNotNone(result['cardiothoracic_area_ratio'])
        self.assertEqual(result['mask_relationship'], 'contained')


if __name__ == '__main__':
    unittest.main()
