import unittest
from unittest.mock import patch
from fastapi import HTTPException
from fetal_ai.routes import CardiacContours, ChamberPair, LandmarkDistance, measure_chamber_pair, measure_contours, measure_landmarks


class FakeConnection:
    def close(self):
        pass


class PanelContourTests(unittest.TestCase):
    def test_uncalibrated_landmarks_return_research_pixel_distance(self):
        analysis = {'metadata': {'format': 'JPEG', 'width': 100, 'height': 100, 'spatial_regions': []},
                    'montage': {'regions': [{'id': 1, 'bounds': [0, 0, 100, 100]}]}}
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), {}, '')), \
             patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis):
            result = measure_landmarks(7, LandmarkDistance(
                start=(1, 1), end=(4, 5), label='Left ventricular dimension',
                region_id=1, anatomical_view='Four-chamber view', cardiac_phase='diastole'))['data']
            self.assertEqual(result['value'], 5.0)
            self.assertEqual(result['unit'], 'pixels')
            self.assertEqual(result['method'], 'pixel-distance')
            self.assertTrue(result['research_candidate'])
            self.assertIsNone(result['calibration'])
            with self.assertRaises(HTTPException):
                measure_landmarks(7, LandmarkDistance(
                    start=(-1, 1), end=(4, 5), label='Left ventricular dimension',
                    region_id=1, anatomical_view='Four-chamber view'))

    def test_same_frame_chamber_areas_produce_numpy_area_ratio(self):
        analysis = {'metadata': {'format': 'JPEG', 'width': 100, 'height': 100, 'spatial_regions': []},
                    'montage': {'regions': [{'id': 1, 'bounds': [0, 0, 100, 100]}]}}
        body = ChamberPair(pair='ventricles', first=[(10, 10), (30, 10), (30, 30), (10, 30)],
                           second=[(40, 10), (50, 10), (50, 30), (40, 30)],
                           region_id=1, anatomical_view='Four-chamber view', cardiac_phase='diastole')
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), {}, '')), \
             patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis):
            result = measure_chamber_pair(7, body, authorization=None)['data']
        self.assertEqual([row['value'] for row in result['measurements'][:2]], [400.0, 200.0])
        self.assertEqual([row['unit'] for row in result['measurements'][:2]], ['pixels²', 'pixels²'])
        self.assertEqual(result['ratio_name'], 'LV/RV area ratio')
        self.assertEqual(result['ratio'], 2.0)
        self.assertFalse(result['measurements'][2]['verified'])

    def test_panel_bounds_and_uncalibrated_result(self):
        analysis = {'metadata': {'format': 'JPEG', 'width': 100, 'height': 100},
                    'montage': {'regions': [{'id': 1, 'bounds': [0, 0, 40, 40]},
                                            {'id': 2, 'bounds': [40, 0, 40, 40]}]}}
        heart = [(5, 5), (10, 5), (10, 10), (5, 10)]
        thorax = [(2, 2), (20, 2), (20, 20), (2, 20)]
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), {}, '')), \
             patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis):
            body = CardiacContours(heart=heart, thorax=thorax, region_id=1, anatomical_view='Four-chamber view')
            data = measure_contours(7, body, authorization=None)['data']
            self.assertEqual(data['heart_pixels2'], 25)
            self.assertFalse(data['verified'])
            self.assertEqual(data['region_id'], 1)
            with self.assertRaises(HTTPException):
                measure_contours(7, CardiacContours(heart=heart, thorax=thorax, region_id=2, anatomical_view='Four-chamber view'), authorization=None)
            with self.assertRaises(HTTPException):
                measure_contours(7, CardiacContours(heart=heart, thorax=thorax, region_id=1, anatomical_view='Aortic arch'), authorization=None)
            with self.assertRaises(HTTPException):
                measure_contours(7, body, authorization='Bearer test')

    def test_calibrated_saved_contours_create_reviewable_measurements(self):
        from unittest.mock import Mock
        analysis = {'metadata': {'format': 'DICOM', 'width': 100, 'height': 100,
                                 'spatial_regions': [{'bounds': [0, 0, 30, 30], 'mm_per_pixel_xy': [0.1, 0.1]}]},
                    'montage': {'regions': [{'id': 1, 'bounds': [0, 0, 30, 30]}]}}
        item = {'id': 7, 'patient_id': 'p', 'visit_id': 'v'}
        collection = Mock()
        collection.find_one.return_value = {'identity': {'pregnancy': 'preg-1', 'fetus': 'fetus-1'}}
        collection.update_one.return_value.matched_count = 1
        body = CardiacContours(heart=[(5, 5), (10, 5), (10, 10), (5, 10)],
                               thorax=[(2, 2), (20, 2), (20, 20), (2, 20)],
                               region_id=1, anatomical_view='Four-chamber view')
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), item, '')), \
             patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis), \
             patch('fetal_ai.routes.reviewer_identity', return_value='reviewer'), \
             patch('fetal_ai.longitudinal.database') as db:
            db.return_value.media = collection
            result = measure_contours(7, body, authorization='Bearer example')['data']

        saved = [event['result'] for event in collection.update_one.call_args.args[1]['$push']['chamber_contour_history']['$each']]
        self.assertEqual([row['name'] for row in saved], ['Cardiac area', 'Thoracic area', 'Cardiothoracic area ratio'])
        self.assertEqual([row['unit'] for row in saved], ['mm²', 'mm²', '%'])
        self.assertEqual(len(result['measurement_ids']), 3)
        self.assertTrue(all(row['method'] == 'paired-contour-area' for row in saved))


if __name__ == '__main__':
    unittest.main()

class ChamberTests(unittest.TestCase):
    def test_calculation_and_authenticated_save(self):
        from fetal_ai.routes import ChamberContour, measure_chamber_contour
        from unittest.mock import Mock
        analysis = {'metadata': {'format': 'JPEG', 'width': 100, 'height': 100},
                    'montage': {'regions': [{'id': 1, 'bounds': [0, 0, 40, 40]}, {'id': 2, 'bounds': [40, 0, 40, 40]}]}}
        item = {'id': 7, 'patient_id': 'p', 'visit_id': 'v', 'url': '/uploads/a.jpg'}
        collection = Mock()
        collection.find_one.return_value = {'identity': {'pregnancy': 'p1', 'fetus': 'f1'}}
        collection.update_one.return_value.matched_count = 1
        body = ChamberContour(chamber='Left ventricle', points=[(5,5),(10,5),(10,10),(5,10)], region_id=1, anatomical_view='Four-chamber view')
        with patch('fetal_ai.routes.record', return_value=(FakeConnection(), item, '')), patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis), patch('fetal_ai.routes.reviewer_identity', return_value='reviewer'), patch('fetal_ai.longitudinal.database') as db:
            db.return_value.media = collection
            result = measure_chamber_contour(7, body, authorization='Bearer example')['data']
            self.assertEqual(result['value'], 25)
            self.assertFalse(result['verified'])
            self.assertEqual(result['saved_by'], 'reviewer')
            collection.update_one.assert_called_once()
