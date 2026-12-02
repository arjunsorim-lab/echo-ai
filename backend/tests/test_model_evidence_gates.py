"""Software fixtures only. These tests do not estimate model performance."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image
import torch

from fetal_ai.evaluate_focus_external import evaluate, reject_overlap
from fetal_ai.landmark_inference import adequate_coverage, decode_landmarks
from fetal_ai.landmark_training import landmark_loss
from fetal_ai.model_evidence import chamber_protocol_passes, dataset_fingerprint


class EvidenceTests(unittest.TestCase):
    def test_localised_target_beats_uniform_and_missing_channels_are_ignored(self):
        uniform = torch.zeros((1, 2, 8, 8))
        target = torch.zeros_like(uniform)
        target[0, 0, 3, 4] = 1
        present = torch.tensor([[1, 0]])
        local = uniform.clone()
        local[0, 0, 3, 4] = 10
        expected = landmark_loss(local, target, present)
        self.assertLess(expected, landmark_loss(uniform, target, present))
        local[0, 1] = torch.randn(8, 8)
        self.assertEqual(expected, landmark_loss(local, target, present))
        with self.assertRaisesRegex(ValueError, 'No annotated'):
            landmark_loss(local, target, torch.zeros_like(present))

    def test_decoder_rejects_uniform_boundary_nonfinite_and_coincident(self):
        logits = np.zeros((2, 8, 8))
        def decode(maps):
            return decode_landmarks(maps, ['a', 'b'], ['a', 'b'], (1, 1, 6, 6), (12, 12))
        with self.assertRaisesRegex(ValueError, 'localised'):
            decode(logits)
        logits[0, 1, 3] = 4
        with self.assertRaisesRegex(ValueError, 'boundary'):
            decode(logits)
        logits[0, 1, 3] = np.nan
        with self.assertRaisesRegex(ValueError, 'Nonfinite'):
            decode(logits)
        logits[0, 1, 3] = 0
        logits[:, 3, 4] = 4
        with self.assertRaisesRegex(ValueError, 'coincide'):
            decode(logits)
        logits[1, 4, 3] = 8
        self.assertEqual(decode(logits), [[6, 4], [4, 6]])

    def test_matching_evidence_and_coverage_are_required(self):
        self.assertTrue(adequate_coverage({'attempted': 10, 'valid': 9, 'valid_patient_count': 5}, 5))
        self.assertFalse(adequate_coverage({'attempted': 10, 'valid': 8, 'valid_patient_count': 5}, 5))
        names = ('LV', 'RV', 'LA', 'RA')
        # Unit-test values only; no real protocol or manifest is created.
        protocol = {'reviewer': 'test fixture', 'minimum_patient_count': 10,
                    'minimum_dice': dict.fromkeys(names, .6), 'dataset_sha256': 'fixture'}
        report = {'dataset_sha256': 'fixture', 'patient_count': 10, 'split': 'test',
                  'per_class': {name: {'dice': .7} for name in names}}
        self.assertTrue(chamber_protocol_passes(protocol, report, names))
        self.assertFalse(chamber_protocol_passes(protocol, {**report, 'dataset_sha256': 'changed'}, names))

    def test_duplicate_pixels_and_original_focus_overlap(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = root / 'dataset.json'
            manifest.write_text('{}')
            for name in ('a.png', 'b.png'):
                Image.new('L', (8, 8), 42).save(root / name)
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                dataset_fingerprint(manifest, [{'image': 'a.png'}, {'image': 'b.png'}])
            archive = root / 'fixture.zip'
            with ZipFile(archive, 'w') as output:
                output.write(root / 'a.png', 'testing/images/a.png')
            with patch('fetal_ai.evaluate_focus_external.open_archive', side_effect=ZipFile):
                with self.assertRaisesRegex(ValueError, 'overlap'):
                    reject_overlap([{'image': 'b.png'}], root, archive)

    def test_withheld_focus_ratio_counts_against_coverage(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'dataset.json'
            heart = np.zeros((8, 8), dtype=bool)
            heart[3:5, 3:5] = True
            thorax = np.zeros_like(heart)
            thorax[2:6, 2:6] = True
            for name, mask in [('heart', heart), ('thorax', thorax)]:
                Image.fromarray(mask.astype('uint8') * 255).save(root / f'{name}.png')
            samples = []
            for i in range(3):
                Image.new('L', (8, 8), i).save(root / f'{i}.png')
                samples.append({'image': f'{i}.png', 'heart_mask': 'heart.png', 'thorax_mask': 'thorax.png',
                                'review_status': 'approved', 'reviewer': 'fixture', 'patient_group_id': str(i)})
            spec = {key: 'fixture' for key in ('dataset', 'source_url', 'usage_permission',
                                                'independence_documentation', 'independence_reviewer')}
            path.write_text(json.dumps({**spec, 'samples': samples}))
            config = root / 'focus.json'
            config.write_text(json.dumps({'sha256': 'fixture-checkpoint'}))
            results = [0.25, None, 'failed']

            def predict(_pixels, *, mask_callback):
                ratio = results.pop(0)
                if ratio == 'failed':
                    return {'status': 'unavailable'}
                mask_callback(heart.copy(), thorax.copy())
                return {'cardiothoracic_area_ratio': ratio}

            with patch.dict('os.environ', {'ECHO_FETAL_FOCUS_MANIFEST': str(config)}), \
                 patch('fetal_ai.evaluate_focus_external.focus_cache_key', return_value='fixture'), \
                 patch('fetal_ai.evaluate_focus_external.reject_overlap'), \
                 patch('fetal_ai.evaluate_focus_external.focus_segmentation', side_effect=predict):
                report = evaluate(path, root / 'unused.zip')
            self.assertEqual((report['attempted'], report['valid'], report['withheld'], report['failed']), (3, 1, 1, 1))
            self.assertEqual(report['coverage'], 1 / 3)
            self.assertEqual(report['ratio_mae'], 0)
            self.assertEqual(report['mask_overlap_count'], 2)
