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
                Image.fromarray((np.arange(1024, dtype=np.uint8) + i).reshape(32,32)).save(root / f'{i}.png')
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
                predict_endpoints(np.zeros((32,32)), root/'model/manifest.json', 'Four-chamber view','Mitral annulus')
            dataset = root / 'dataset.json'
            original = dataset.read_bytes()
            dataset.write_bytes(original + b'\n')
            with self.assertRaisesRegex(ValueError, 'does not match'):
                evaluate(root, root / 'model')
            dataset.write_bytes(original)
            checkpoint = root / 'model/landmark-unet.pt'
            checkpoint.write_bytes(checkpoint.read_bytes() + b'unexpected')
            with self.assertRaisesRegex(ValueError, 'does not match'):
                evaluate(root, root / 'model')
            samples[0]['review_status'] = 'pending'
            with self.assertRaisesRegex(ValueError, 'review'):
                LandmarkDataset(root, samples, ['synthetic-a'],32)[0]

    def test_persisted_offset_panel_prediction_and_export(self):
        import sqlite3
        from fetal_ai import routes
        source = np.arange(120).reshape(10, 12)
        panel = {'id': 2, 'bounds': [4, 3, 5, 4]}
        label, view = 'Mitral annulus', 'Four-chamber view'
        def record(_):
            conn = sqlite3.connect(':memory:')
            conn.row_factory = sqlite3.Row
            routes.init_tables(conn)
            conn.execute('INSERT INTO fetal_ai_analysis (media_id, metadata_json, montage_json) VALUES (?, ?, ?)',
                         (1, json.dumps({'width': 12, 'height': 10, 'spatial_regions': [
                              {'bounds': [4, 3, 8, 6], 'mm_per_pixel_xy': [0.5, 1.0]}]}),
                          json.dumps({'regions': [panel]})))
            conn.commit()
            return conn, {'id': 1, 'patient_id': 'software-fixture', 'visit_id': 'visit', 'url': '/uploads/synthetic.png'}, 'synthetic.png'
        history = {'measurements': [{'measurement_id': 'm', 'result': {
            'name': label, 'anatomical_view': view, 'region_id': 2, 'method': 'calibrated-distance',
            'source': 'Manual landmarks in original image coordinates', 'points': [[5, 4], [7, 5]],
        }}], 'reviews': [{'measurement_id': 'm', 'state': 'approved', 'reviewer': 'fixture'}]}
        with patch.object(routes, 'record', side_effect=record), \
             patch.object(routes, 'load_image', return_value=(source, {})), \
             patch.object(routes, 'measurement_review_history', return_value={'data': history}), \
             patch.dict('os.environ', {'ECHO_FETAL_LANDMARK_MANIFEST': 'fixture.json'}), \
             patch('fetal_ai.landmark_inference.predict_endpoints', return_value={'points': [[1, 1], [3, 2]]}) as predict:
            result = routes.predict_landmarks(1, routes.LandmarkPrediction(
                label=label, anatomical_view=view, region_id=2))['data']
            self.assertEqual(result['points'], [[5, 4], [7, 5]])
            self.assertEqual(result['unit'], 'mm')
            self.assertAlmostEqual(result['value'], np.sqrt(2))
            from fetal_ai.image_processing import normalise
            np.testing.assert_array_equal(predict.call_args.args[0],
                (normalise(source[3:7, 4:9]) * 255).astype('uint8'))
            export = routes.export_landmark_archive(1, 'fixture')
        with zipfile.ZipFile(io.BytesIO(export.body)) as archive:
            sample = json.loads(archive.read('dataset.json'))['samples'][0]
            self.assertEqual(list(sample['landmarks'].values()), [[1, 1], [3, 2]])
            self.assertEqual(Image.open(io.BytesIO(archive.read(sample['image']))).size, (5, 4))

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
