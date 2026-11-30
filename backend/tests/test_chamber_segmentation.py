import unittest

import numpy as np

from fetal_ai.chamber_segmentation import (
    ANATOMICAL_CHANNELS, assess_prediction_quality, calibrated_class_areas,
    same_frame_area_ratios, segment_unlabelled,
)


class ChamberInputTests(unittest.TestCase):
    def test_published_channel_order_is_explicit(self):
        self.assertEqual(ANATOMICAL_CHANNELS, {
            '0': 'Left ventricle', '1': 'Left atrium', '2': 'Right ventricle',
            '3': 'Right atrium', '4': 'Background',
        })

    def test_invalid_image_is_rejected_before_model_loading(self):
        for image in (np.empty((0, 0)), np.array([[float('nan')]]), np.zeros((5, 5, 4))):
            with self.subTest(shape=image.shape), self.assertRaises(ValueError):
                segment_unlabelled(image, '/nonexistent/checkpoint.pth')

    def test_93_percent_single_chamber_mask_is_withheld(self):
        # Isolated mask fixture: the labels sum to one image partition.
        labels = np.full((100, 100), 4, dtype=np.uint8)
        labels.flat[:9360] = 0
        labels.flat[9360:9570] = 1
        labels.flat[9570:9780] = 2
        labels.flat[9780:9990] = 3
        quality = assess_prediction_quality(labels)
        self.assertFalse(quality['measurements_eligible'])
        self.assertTrue(any('93.6%' in flag for flag in quality['flags']))

    def test_predicted_foreground_touching_edge_is_withheld(self):
        labels = np.full((12, 12), 4, dtype=np.uint8)
        labels[0:2, 0:2] = 0
        labels[3:5, 3:5] = 1
        labels[6:8, 6:8] = 2
        labels[9:11, 9:11] = 3
        labels[1:3, 9:11] = 3
        labels[0, 0] = 0
        quality = assess_prediction_quality(labels)
        self.assertFalse(quality['measurements_eligible'])
        self.assertTrue(any('touches the panel boundary' in flag for flag in quality['flags']))

    def test_mm2_areas_require_valid_calibration(self):
        counts = {'0': 100, '1': 30, '2': 50, '3': 20, '4': 500}
        result = calibrated_class_areas(counts, [0.2, 0.5])
        self.assertEqual(result['Left ventricle'], 10.0)
        self.assertEqual(result['Right atrium'], 2.0)
        for spacing in (None, [0.2], [0, 0.5], [float('nan'), 1]):
            with self.subTest(spacing=spacing), self.assertRaises((ValueError, TypeError)):
                calibrated_class_areas(counts, spacing)

    def test_dimensionless_chamber_ratios_use_numpy_and_qc_gate(self):
        counts = {'Left ventricle': 120, 'Right ventricle': 100,
                  'Left atrium': 60, 'Right atrium': 75}
        result = same_frame_area_ratios(counts, {'measurements_eligible': True})
        self.assertEqual(result, {'LV/RV area ratio': 1.2, 'LA/RA area ratio': 0.8})
        self.assertIsNone(same_frame_area_ratios(counts, {'measurements_eligible': False}))

