import unittest

from fetal_ai.measurements import cardiac_axis_degrees, chamber_area, contour_measurement
from fetal_ai.routes import selected_frame_spacing


class CalibrationValidationTests(unittest.TestCase):
    def test_invalid_spacing_cannot_create_physical_areas(self):
        heart = [(5, 5), (10, 5), (10, 10), (5, 10)]
        thorax = [(2, 2), (20, 2), (20, 20), (2, 20)]
        for spacing in ([0, 1], [-1, 1], [float('nan'), 1]):
            regions = [{'bounds': [0, 0, 30, 30], 'mm_per_pixel_xy': spacing}]
            with self.subTest(spacing=spacing):
                with self.assertRaises(ValueError):
                    chamber_area(heart, regions, (30, 30))
                with self.assertRaises(ValueError):
                    contour_measurement(heart, thorax, regions, (30, 30))

    def test_axis_rejects_nonfinite_vectors(self):
        with self.assertRaises(ValueError):
            cardiac_axis_degrees([float('nan'), 1], [1, 0])
        self.assertAlmostEqual(cardiac_axis_degrees([0, 1], [1, 0]), -90)

    def test_spatial_calibration_must_cover_the_whole_selected_panel(self):
        metadata = {'spatial_regions': [
            {'bounds': [10, 20, 109, 119], 'mm_per_pixel_xy': [0.1, 0.2]},
        ]}
        self.assertEqual(selected_frame_spacing(metadata, [20, 30, 50, 60]), [0.1, 0.2])
        self.assertIsNone(selected_frame_spacing(metadata, [0, 0, 50, 60]))
        self.assertIsNone(selected_frame_spacing(metadata, [0, 0, 0, 10]))
