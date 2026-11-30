import tempfile
import unittest
from pathlib import Path

import numpy as np
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian

from fetal_ai.cine import cine_metadata, extract_dicom_frame, track_template
from fetal_ai.doppler import waveform
from fetal_ai.measurements import contour_measurement
from fetal_ai.references import evaluate_reference
from fetal_ai.measurements import research_area_ratio


class ResearchToolsTests(unittest.TestCase):
    def test_focus_area_ratio_rejects_invalid_measurement_inputs(self):
        self.assertAlmostEqual(research_area_ratio(2224, 11187, 0), 2224 / 11187)
        self.assertIsNone(research_area_ratio(0, 11187, 0))
        self.assertIsNone(research_area_ratio(2224, 11187, 0.02))
        self.assertIsNone(research_area_ratio(2224, 1800, 0))

    def test_anisotropic_contours(self):
        region = {'bounds': [0, 0, 10, 10], 'mm_per_pixel_xy': [0.5, 2]}
        result = contour_measurement([(2, 2), (4, 2), (4, 4), (2, 4)],
                                     [(1, 1), (5, 1), (5, 5), (1, 5)], [region])
        self.assertEqual(result['heart_mm2'], 4)
        self.assertEqual(result['thorax_mm2'], 16)
        self.assertEqual(result['cardiothoracic_area_ratio'], 0.25)
        self.assertFalse(result['verified'])

    def test_synthetic_transformed_reference_and_domain(self):
        spec = {'source': 'Synthetic fixture', 'population': 'Synthetic', 'version': '1',
                'approved_by': 'Fixture', 'units': 'mm', 'gestational_days': [100, 200],
                'method': 'lms', 'l': [{'coefficient': 1}], 'm': [{'coefficient': 10}],
                's': [{'coefficient': 0.1}]}
        result = evaluate_reference(spec, value=12, units='mm', gestational_days=150, biometrics={})
        self.assertAlmostEqual(result['z_score'], 2)
        with self.assertRaises(ValueError):
            evaluate_reference(spec, value=12, units='mm', gestational_days=201, biometrics={})

    def test_calibrated_waveform_preserves_signed_axis(self):
        region = {'bounds': [10, 20, 30, 40], 'origin_px': [10, 40],
                  'origin_value': [0, 0], 'delta_xy': [0.1, -2]}
        result = waveform([(10, 30), (11, 25), (12, 35)], [region])
        self.assertEqual([point[1] for point in result['samples']], [20, 30, 10])
        self.assertAlmostEqual(result['ri_candidate'], 2 / 3)
        with self.assertRaises(ValueError):
            waveform([(12, 30), (11, 25), (10, 35)], [region])

    def test_template_tracker_follows_seeded_motion(self):
        template = np.random.default_rng(17).integers(0, 255, (12, 12), dtype=np.uint8)
        frames = []
        for x in (15, 18, 20):
            frame = np.zeros((50, 50), dtype=np.uint8)
            frame[10:22, x:x+12] = template
            frames.append(frame)
        track = track_template(iter(frames), (15, 10, 12, 12))
        self.assertEqual([item['x'] for item in track], [15, 18, 20])

    def test_extract_and_time_multiframe_dicom(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'cine.dcm'
            meta = FileMetaDataset()
            meta.TransferSyntaxUID = ExplicitVRLittleEndian
            ds = FileDataset(path, {}, file_meta=meta, preamble=b'\x00' * 128)
            ds.Rows = ds.Columns = 3
            ds.NumberOfFrames = 3
            ds.FrameTime = 40
            ds.SamplesPerPixel = 1
            ds.PhotometricInterpretation = 'MONOCHROME2'
            ds.BitsAllocated = ds.BitsStored = 8
            ds.HighBit = 7
            ds.PixelRepresentation = 0
            ds.PixelData = np.arange(27, dtype=np.uint8).tobytes()
            ds.save_as(path)
            self.assertEqual(cine_metadata(path)['timestamps_seconds'], [0, 0.04, 0.08])
            self.assertTrue(extract_dicom_frame(path, 2).startswith(b'\x89PNG'))
            with self.assertRaises(ValueError):
                extract_dicom_frame(path, 3)
