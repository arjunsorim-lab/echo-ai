import unittest
from unittest.mock import Mock, patch
from fastapi import HTTPException
from fetal_ai.routes import MeasurementReview, review_measurement, measurement_review_history

class Connection:
    def close(self): pass

class MeasurementReviewTests(unittest.TestCase):
    def test_authentication_scope_and_calibration(self):
        identity = {'pregnancy': 'pregnancy1', 'fetus': 'fetus1'}
        measurement_id = 'a' * 32
        entry = {'measurement_id': measurement_id, 'pregnancy': 'pregnancy1', 'fetus': 'fetus1', 'result': {'calibration': {'spacing': [1, 1]}}}
        collection = Mock()
        collection.find_one.return_value = {'identity': identity, 'chamber_contour_history': [entry], 'measurement_review_history': []}
        collection.update_one.return_value.matched_count = 1
        item = {'patient_id': 'patient', 'visit_id': 'visit'}
        with patch('fetal_ai.routes.record', return_value=(Connection(), item, '')), patch('fetal_ai.routes.reviewer_identity', return_value='clinician'), patch('fetal_ai.longitudinal.database') as db:
            db.return_value.media = collection
            response = review_measurement(1, measurement_id, MeasurementReview(state='approved', reason='checked'), authorization='Bearer test')
            self.assertEqual(response['data']['reviewer'], 'clinician')
            self.assertEqual(response['data']['state'], 'approved')
            self.assertEqual(len(measurement_review_history(1, authorization='Bearer test')['data']['measurements']), 1)
            entry['result']['calibration'] = None
            with self.assertRaises(HTTPException) as failure:
                review_measurement(1, measurement_id, MeasurementReview(state='approved', reason='checked'), authorization='Bearer test')
            self.assertEqual(failure.exception.status_code, 422)
            entry['fetus'] = 'different'
            with self.assertRaises(HTTPException) as failure:
                review_measurement(1, measurement_id, MeasurementReview(state='rejected', reason='wrong fetus'), authorization='Bearer test')
            self.assertEqual(failure.exception.status_code, 404)

    def test_reference_protocol_rejects_different_phase(self):
        from fetal_ai.references import validate_measurement_protocol
        protocol = {'name': 'Test measurement', 'anatomical_view': 'Four-chamber view',
                    'cardiac_phase': 'diastole', 'measurement_method': 'polygon-area'}
        validate_measurement_protocol(protocol, protocol)
        with self.assertRaises(ValueError):
            validate_measurement_protocol(protocol, {**protocol, 'cardiac_phase': 'systole'})
        with self.assertRaises(ValueError):
            validate_measurement_protocol(protocol, {})

    def test_superseded_measurement_cannot_be_approved(self):
        identity = {'pregnancy': 'p', 'fetus': 'f'}
        measurement_id = 'b' * 32
        entry = {'measurement_id': measurement_id, **identity, 'result': {'calibration': {'spacing': [1, 1]}}}
        collection = Mock()
        collection.find_one.return_value = {'identity': identity, 'chamber_contour_history': [entry, {'supersedes': measurement_id}]}
        item = {'patient_id': 'patient', 'visit_id': 'visit'}
        with patch('fetal_ai.routes.record', return_value=(Connection(), item, '')), patch('fetal_ai.routes.reviewer_identity', return_value='clinician'), patch('fetal_ai.longitudinal.database') as db:
            db.return_value.media = collection
            with self.assertRaises(HTTPException) as failure:
                review_measurement(1, measurement_id, MeasurementReview(state='approved', reason='checked'), authorization='Bearer test')
            self.assertEqual(failure.exception.status_code, 409)
            collection.update_one.assert_not_called()


if __name__ == '__main__': unittest.main()
