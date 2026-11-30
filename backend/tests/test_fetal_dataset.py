import unittest
from unittest.mock import patch
from fetal_ai.routes import scientific_dataset


class FakeConnection:
    def close(self):
        pass


class FakeCollection:
    def __init__(self, document):
        self.document = document

    def find_one(self, *_args, **_kwargs):
        return self.document


class DatasetTests(unittest.TestCase):
    def test_actual_records_and_empty_dataset(self):
        item = {'patient_id': 'p', 'visit_id': 'v'}
        axis = {'name': 'Cardiac axis', 'value': 46.6, 'unit': 'degrees', 'source': 'OCR', 'verified': False}
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), item, '')), patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value={'measurements': [axis]}):
            rows = scientific_dataset(42)['data']
            self.assertEqual(rows[0]['value'], 46.6)
            self.assertFalse(rows[0]['verified'])
            self.assertIn(b'Cardiac axis', scientific_dataset(42, 'csv').body)
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), item, '')), patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value={'measurements': []}):
            self.assertEqual(scientific_dataset(42)['data'], [])

    def test_dataset_includes_current_reviewed_measurements_and_excludes_superseded(self):
        item = {'patient_id': 'p', 'visit_id': 'v'}
        current_id, old_id = 'a' * 32, 'b' * 32
        document = {
            'identity': {'pregnancy': 'preg-1', 'fetus': 'fetus-1'},
            'chamber_contour_history': [
                {'measurement_id': old_id, 'result': {'name': 'Left ventricle area', 'value': 10, 'unit': 'mm²'}, 'pregnancy': 'preg-1', 'fetus': 'fetus-1'},
                {'measurement_id': current_id, 'supersedes': old_id, 'reason': 'Corrected contour', 'reviewer': 'reviewer-1', 'result': {
                    'name': 'Left ventricle area', 'value': 12.5, 'unit': 'mm²', 'anatomical_view': 'Four-chamber view',
                    'method': 'polygon-area', 'source': 'Manual contour', 'calibration': {'spacing': [0.1, 0.1]},
                }, 'pregnancy': 'preg-1', 'fetus': 'fetus-1'},
            ],
            'measurement_review_history': [{'measurement_id': current_id, 'state': 'approved', 'reviewer': 'reviewer-2', 'timestamp': '2026-11-28T00:00:00Z', 'pregnancy': 'preg-1', 'fetus': 'fetus-1'}],
        }
        store = type('Store', (), {'media': FakeCollection(document)})()
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), item, '')), patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value={'measurements': []}), patch('fetal_ai.longitudinal.database', return_value=store):
            rows = scientific_dataset(42)['data']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['measurement_id'], current_id)
        self.assertEqual(rows[0]['value'], 12.5)
        self.assertEqual(rows[0]['verification_status'], 'approved')
        self.assertEqual(rows[0]['reviewer'], 'reviewer-2')
        self.assertEqual(rows[0]['correction_reason'], 'Corrected contour')
        self.assertEqual(rows[0]['calibration_status'], 'calibrated')


if __name__ == '__main__':
    unittest.main()
