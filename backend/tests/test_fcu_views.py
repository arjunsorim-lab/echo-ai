"""Software checks. No clinical labels or model performance are created."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from fetal_ai import fcu_views


class FCUReviewTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.manifest = self.root / 'annotations.csv'
        self.rows = [
            dict(zip(fcu_views.FIELDS, (f'images/A001/{i}.jpg', 'A001', '', '', '', 'unverified')))
            for i in range(1, 6)
        ]
        fcu_views.write_manifest(self.manifest, self.rows)

    def test_blank_manifest_cannot_train(self):
        with self.assertRaisesRegex(ValueError, 'No verified views'):
            fcu_views.verified_rows(self.manifest)

    def test_missing_patient_does_not_write_assignment(self):
        with patch('builtins.input', side_effect=['reviewer-fixture', '', '1']):
            with self.assertRaisesRegex(ValueError, 'confirmed patient ID'):
                fcu_views.review(self.root, 'A001')
        self.assertEqual(fcu_views.read_manifest(self.manifest), self.rows)

    def test_verified_status_alone_cannot_train(self):
        self.rows[0]['verification_status'] = 'verified'
        fcu_views.write_manifest(self.manifest, self.rows)
        with self.assertRaisesRegex(ValueError, 'Invalid verified entry'):
            fcu_views.verified_rows(self.manifest)

    def test_empty_confusion_matrix_has_no_accuracy(self):
        report = fcu_views.summarize(np.zeros((5, 5), dtype=int))
        self.assertIsNone(report['accuracy'])
        self.assertTrue(all(value['recall'] is None for value in report['per_class'].values()))

    def test_resnet_forward_has_five_logits_without_training(self):
        try:
            import torch
            import torchvision
        except ImportError:
            self.skipTest('PyTorch and torchvision required')
        model = fcu_views.build_model(pretrained=False).eval()
        with torch.inference_mode():
            output = model(torch.zeros(1, 3, 64, 64))
        self.assertEqual(tuple(output.shape), (1, 5))
        self.assertTrue(torch.isfinite(output).all())


if __name__ == '__main__':
    unittest.main()
