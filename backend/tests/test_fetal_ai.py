import asyncio
import io
import json
import os
import tempfile
import unittest

import httpx
from PIL import Image

import main
from fetal_ai.measurements import cine_measurements, distance_mm, fractional_shortening, ventricular_ratio


class FetalResearchTests(unittest.TestCase):
    def test_math_requires_calibration(self):
        self.assertEqual(distance_mm((0, 0), (3, 4), (1, 1)), 5)
        self.assertEqual(fractional_shortening(10, 7), 30)
        self.assertEqual(ventricular_ratio(12, 10), 1.2)
        cine = cine_measurements([0.0, 1.0, 2.0], [0, 1, 2], 0, 1,
                                 ed_area=20, es_area=10, ed_dimension=6, es_dimension=3)
        self.assertEqual([round(value['value'], 1) for value in cine], [60.0, 50.0, 50.0])
        with self.assertRaises(ValueError):
            distance_mm((0, 0), (3, 4), None)

    def test_upload_analysis_and_classification(self):
        with tempfile.TemporaryDirectory() as directory:
            old_db, old_uploads = main.DB_PATH, main.UPLOADS_DIR
            main.DB_PATH = os.path.join(directory, 'test.db')
            main.UPLOADS_DIR = os.path.join(directory, 'uploads')
            os.makedirs(main.UPLOADS_DIR)
            static = next(route.app for route in main.app.routes if getattr(route, 'path', None) == '/uploads')
            old_directory, old_directories = static.directory, static.all_directories
            static.directory = main.UPLOADS_DIR
            static.all_directories = [main.UPLOADS_DIR]
            try:
                main.init_db()
                db = main.get_db()
                patient = db.execute("INSERT INTO patients (patient_id, first_name) VALUES ('test', 'Test')").lastrowid
                visit = db.execute("INSERT INTO visits (patient_id, scan_type) VALUES (?, 'Fetal Echo')", (patient,)).lastrowid
                db.commit(); db.close()
                async def run():
                    transport = httpx.ASGITransport(app=main.app)
                    async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
                        content = io.BytesIO(); Image.new('L', (16, 16), 50).save(content, format='PNG')
                        payload = {'patient_id': str(patient), 'visit_id': str(visit)}
                        bad = await client.post('/api/media-upload', data=payload, files={'file': ('bad.png', b'bad', 'image/png')})
                        self.assertEqual(bad.status_code, 422)
                        wrong = await client.post('/api/media-upload', data={'patient_id': '999', 'visit_id': str(visit)}, files={'file': ('a.png', content.getvalue(), 'image/png')})
                        self.assertEqual(wrong.status_code, 400)
                        upload = await client.post('/api/media-upload', data=payload, files={'file': ('a.png', content.getvalue(), 'image/png')})
                        self.assertEqual(upload.status_code, 200, upload.text)
                        item = upload.json()['data']; image_id = item['id']
                        self.assertEqual((item['name'], item['type'], item['patient_id'], item['visit_id']), ('a.png', 'image/png', str(patient), str(visit)))
                        served = await client.get(item['url'])
                        self.assertEqual(served.status_code, 200)
                        self.assertEqual(served.content, content.getvalue())
                        listing = await client.get('/api/resources/media-records')
                        self.assertTrue(any(record['id'] == image_id for record in listing.json()['data']))
                        with open(os.path.join(main.UPLOADS_DIR, os.path.basename(item['url'])), 'rb') as original:
                            self.assertEqual(original.read(), content.getvalue())
                        result = await client.post(f'/api/fetal-ai/images/{image_id}/analyse')
                        self.assertEqual(result.status_code, 200, result.text)
                        self.assertEqual(result.json()['data']['metadata']['width'], 16)
                        self.assertIsNone(result.json()['data']['image_quality'])
                        db = main.get_db()
                        db.execute('UPDATE fetal_ai_analysis SET montage_json=? WHERE media_id=?',
                                   (json.dumps({'version': 4, 'regions': [], 'measurements': [
                                       {'name': 'Cardiac axis', 'value': 46.6, 'unit': 'degrees',
                                        'source': 'Printed text (OCR)', 'verified': False}]}), image_id))
                        db.commit(); db.close()
                        loaded_axis = await client.get(f'/api/fetal-ai/images/{image_id}')
                        self.assertEqual(loaded_axis.json()['data']['measurements'][0]['value'], 46.6)
                        self.assertEqual(loaded_axis.json()['data']['graphs'], [])
                        ratio = await client.post(f'/api/fetal-ai/images/{image_id}/ventricular-ratio',
                                                  json={'left_mm': 12, 'right_mm': 10})
                        self.assertEqual(ratio.status_code, 200, ratio.text)
                        self.assertEqual(ratio.json()['data']['value'], 1.2)
                        from unittest.mock import patch
                        import hashlib

                        db = main.get_db()
                        scan = db.execute(
                            "INSERT INTO scans (patient_id, visit_id, scan_type, findings) VALUES (?, ?, 'Fetal Echo', ?)",
                            (patient, visit, '{"no_of_fetuses":"2"}'),
                        ).lastrowid
                        db.commit()
                        db.close()
                        review = f'/api/fetal-ai/images/{image_id}/reviews'
                        body = {'scan_id': scan, 'fetus_number': 2, 'state': 'draft', 'findings': 'Synthetic clinician note'}
                        auth = {'Authorization': 'Bearer test-review-credential'}
                        digest = hashlib.sha256(b'test-review-credential').hexdigest()
                        with patch.dict(os.environ, {'ECHO_FETAL_REVIEWERS': json.dumps({'Test reviewer': digest})}):
                            self.assertEqual((await client.post(review, json=body)).status_code, 401)
                            draft = await client.post(review, json=body, headers=auth)
                            self.assertEqual(draft.status_code, 200, draft.text)
                            report = await client.get(f'/api/scans/{scan}')
                            self.assertEqual(report.json()['data']['approved_fetal_findings'], [])
                            wrong_fetus = await client.post(review, json={**body, 'fetus_number': 1, 'state': 'approved'}, headers=auth)
                            self.assertEqual(wrong_fetus.status_code, 409)
                            approved = await client.post(review, json={**body, 'state': 'approved'}, headers=auth)
                            self.assertEqual(approved.status_code, 200, approved.text)
                            report = await client.get(f'/api/scans/{scan}')
                            self.assertEqual(report.json()['data']['approved_fetal_findings'][0]['fetus_number'], 2)
                            history = await client.get(review, headers=auth)
                            self.assertEqual([row['state'] for row in history.json()['data']], ['approved', 'draft'])
                            self.assertEqual((await client.get('/api/resources/fetal_ai_reviews')).status_code, 404)
                        config_path = os.path.join(directory, 'reference.json')
                        with open(config_path, 'w') as file:
                            json.dump({'synthetic': {'source': 'Fixture only', 'population': 'Fixture', 'version': '1',
                                'approved_by': 'Fixture', 'units': 'mm', 'gestational_days': [100, 200],
                                'method': 'normal', 'center': [{'coefficient': 10}], 'scale': [{'coefficient': 2}]}}, file)
                        db = main.get_db()
                        db.execute('UPDATE scans SET findings=? WHERE id=?', ('{"no_of_fetuses":"2","ga_weeks":"20","ga_days":"0"}', scan))
                        db.commit()
                        db.close()
                        with patch.dict(os.environ, {'ECHO_FETAL_REFERENCE_CONFIG': config_path}):
                            reference = await client.post(f'/api/fetal-ai/scans/{scan}/z-score',
                                                          json={'reference_id': 'synthetic', 'value': 14, 'units': 'mm'})
                            self.assertEqual(reference.status_code, 200, reference.text)
                            self.assertEqual(reference.json()['data']['gestational_days'], 140)
                            self.assertEqual(reference.json()['data']['z_score'], 2)
                        label = await client.put(f'/api/fetal-ai/images/{image_id}/classification', json={'view': 'Four-chamber view'})
                        self.assertEqual(label.status_code, 200)
                        loaded = await client.get(f'/api/fetal-ai/images/{image_id}')
                        self.assertEqual(loaded.json()['data']['classification']['manual_view'], 'Four-chamber view')
                        self.assertFalse(loaded.json()['data']['classification']['verified'])
                        from pydicom.dataset import FileDataset, FileMetaDataset
                        from pydicom.uid import ExplicitVRLittleEndian, generate_uid
                        import numpy as np
                        meta = FileMetaDataset(); meta.TransferSyntaxUID = ExplicitVRLittleEndian
                        meta.MediaStorageSOPClassUID = generate_uid(); meta.MediaStorageSOPInstanceUID = generate_uid()
                        ds = FileDataset(None, {}, file_meta=meta, preamble=b'\0' * 128)
                        ds.Rows = 4; ds.Columns = 4; ds.SamplesPerPixel = 1
                        ds.PhotometricInterpretation = 'MONOCHROME2'; ds.BitsAllocated = 16
                        ds.BitsStored = 16; ds.HighBit = 15; ds.PixelRepresentation = 0
                        ds.PixelData = np.arange(16, dtype=np.uint16).tobytes()
                        from pydicom.dataset import Dataset
                        region = Dataset()
                        region.PhysicalUnitsXDirection = region.PhysicalUnitsYDirection = 3
                        region.PhysicalDeltaX = region.PhysicalDeltaY = 0.1
                        region.RegionLocationMinX0 = region.RegionLocationMinY0 = 0
                        region.RegionLocationMaxX1 = region.RegionLocationMaxY1 = 3
                        ds.SequenceOfUltrasoundRegions = [region]
                        dicom = io.BytesIO(); ds.save_as(dicom, enforce_file_format=True)
                        uploaded = await client.post('/api/media-upload', data=payload, files={'file': ('scan.dcm', dicom.getvalue(), 'application/octet-stream')})
                        self.assertEqual(uploaded.status_code, 200, uploaded.text)
                        dicom_id = uploaded.json()['data']['id']
                        preview = await client.get(f'/api/media/{dicom_id}/dicom-preview')
                        self.assertEqual(preview.status_code, 200, preview.text)
                        self.assertEqual(preview.headers['content-type'], 'image/png')
                        self.assertEqual(Image.open(io.BytesIO(preview.content)).size, (4, 4))
                        analysed = await client.post(f'/api/fetal-ai/images/{dicom_id}/analyse')
                        self.assertEqual(analysed.status_code, 200, analysed.text)
                        endpoint = f'/api/fetal-ai/images/{dicom_id}/landmark-distance'
                        measured = await client.post(endpoint, json={'start': [0, 0], 'end': [3, 0]})
                        self.assertEqual(measured.status_code, 200, measured.text)
                        self.assertAlmostEqual(measured.json()['data']['value'], 3)
                        outside = await client.post(endpoint, json={'start': [0, 0], 'end': [4, 0]})
                        self.assertEqual(outside.status_code, 422)
                asyncio.run(run())
            finally:
                static.directory, static.all_directories = old_directory, old_directories
                main.DB_PATH, main.UPLOADS_DIR = old_db, old_uploads

if __name__ == '__main__':
    unittest.main()
