"""Isolated software tests, not anatomical model validation."""
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch, MagicMock
import numpy as np
import torch
from PIL import Image
from fetal_ai.chamber_training import augment_chamber_batch
from fetal_ai.landmark_training import LandmarkDataset, train
from fetal_ai.evaluate_landmarks import evaluate
from fetal_ai.landmark_inference import predict_endpoints


class LandmarkPipelineTests(unittest.TestCase):
    def test_flip_keeps_anatomical_identity(self):
        mask = torch.ones((1, 32, 32), dtype=torch.long)
        with patch('torch.rand', return_value=torch.zeros(1)):
            _, augmented = augment_chamber_batch(torch.ones((1, 1, 32, 32)), mask)
        self.assertEqual(set(augmented.unique().tolist()) - {0}, {1})

    def test_train_evaluate_and_gate(self):
        torch.set_num_threads(1)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            samples = []
            for i in range(3):
                Image.fromarray(np.arange(1024, dtype=np.uint8).reshape(32,32)).save(root / f'{i}.png')
                samples.append({'image': f'{i}.png', 'patient_group_id': str(i),
                    'review_status': 'approved', 'reviewer': 'synthetic-reviewer',
                    'landmarks': {'synthetic-a': [8,8], 'synthetic-b': [24,24]}})
            (root / 'dataset.json').write_text(json.dumps({'landmark_names': ['synthetic-a','synthetic-b'], 'samples': samples}))
            history = train(root, root / 'model', size=32)
            self.assertTrue(np.isfinite(history[0]['train_loss']))
            report = evaluate(root, root / 'model')
            self.assertEqual(report['patient_count'], 1)
            self.assertEqual(len(report['sha256']),64)
            with self.assertRaisesRegex(ValueError, 'approval'):
                predict_endpoints(np.zeros((32,32)), root/'model/manifest.json', 'view','metric')
            samples[0]['review_status'] = 'pending'
            with self.assertRaisesRegex(ValueError, 'review'):
                LandmarkDataset(root, samples, ['synthetic-a'],32)[0]

    def test_export_contains_coordinate_aligned_image(self):
        from fetal_ai import routes
        manifest = {'samples': [{'image':'images/1.png'}], 'landmark_names': []}
        with patch.object(routes, 'export_landmark_labels', return_value=manifest), \
             patch.object(routes, 'record', return_value=(MagicMock(),{},'synthetic.png')), \
             patch.object(routes, 'load_image', return_value=(np.arange(120).reshape(10,12), {})):
            result = routes.export_landmark_archive(1, 'test-credential')
        with zipfile.ZipFile(io.BytesIO(result.body)) as archive:
            self.assertEqual(Image.open(io.BytesIO(archive.read('images/1.png'))).size,(12,10))
            self.assertEqual(json.loads(archive.read('dataset.json')),manifest)

if __name__ == '__main__':
    unittest.main()
