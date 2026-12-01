import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from PIL import Image

from fetal_ai.dataset_validation import validate_dataset
from fetal_ai.research_status import model_evaluation
from fetal_ai.resnet18_inference import checked_manifest, predict_view


class ResearchEvaluationTests(unittest.TestCase):
    def test_reports_are_read_only_and_pilot_is_not_anatomy(self):
        data = model_evaluation()
        self.assertFalse(data['slot_pilot']['anatomical_inference_enabled'])
        self.assertEqual(sum(map(sum, data['slot_pilot']['confusion_matrix'])),
                         data['slot_pilot']['image_counts'][-1])
        self.assertFalse(data['fh3k_audit']['chamber_training_eligible'])

    def test_pilot_cannot_be_used_as_inference_manifest(self):
        with TemporaryDirectory() as directory:
            manifest = Path(directory) / 'manifest.json'
            manifest.write_text(json.dumps(model_evaluation()['slot_pilot']))
            with self.assertRaisesRegex(ValueError, 'approved anatomical'):
                checked_manifest(manifest)

    def test_uniform_model_output_abstains(self):
        import torch

        with patch('fetal_ai.resnet18_inference.checked_manifest', return_value=('fixture', 'digest', .7)), \
             patch('fetal_ai.resnet18_inference.load_anatomical_model',
                   return_value=lambda tensor: torch.zeros((len(tensor), 5))):
            result = predict_view(np.zeros((48, 64), dtype=np.uint8), 'fixture.json')
        self.assertEqual(result['status'], 'Uncertain')
        self.assertNotIn('scores', result)

    def test_dataset_checks_images_masks_metadata_and_splits(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('a.png', 'b.png'):
                Image.new('L', (8, 8)).save(root / name)
            Image.new('L', (4, 4)).save(root / 'mask.png')
            rows = [
                {'image_path': 'a.png', 'mask_path': 'mask.png', 'anatomical_view': 'test-A',
                 'split': 'train', 'patient_group_id': 'fixture'},
                {'image_path': 'b.png', 'mask_path': 'missing.png', 'anatomical_view': 'test-B',
                 'split': 'test', 'patient_group_id': 'fixture'},
            ]
            errors = ' '.join(validate_dataset(rows, root, ('test-A', 'test-B'),
                                               require_masks=True, require_calibration=True))
            for fragment in ('Duplicate', 'Conflicting', 'mask geometry', 'missing or unreadable mask',
                             'invalid calibration', 'Patient leakage', 'incomplete class coverage'):
                self.assertIn(fragment, errors)
