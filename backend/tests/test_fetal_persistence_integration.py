"""HTTP integration tests using an isolated in-memory replacement for MongoDB."""
import asyncio
import csv
import hashlib
import io
import json
import os
import tempfile
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import sys
import types

import httpx
from fastapi import FastAPI

try:
    from pymongo.errors import PyMongoError  # noqa: F401
except ModuleNotFoundError:
    # These integration tests inject an in-memory collection, so PyMongo itself is not needed.
    pymongo_stub = types.ModuleType('pymongo')
    errors_stub = types.ModuleType('pymongo.errors')
    errors_stub.PyMongoError = type('PyMongoError', (Exception,), {})
    pymongo_stub.errors = errors_stub
    sys.modules['pymongo'] = pymongo_stub
    sys.modules['pymongo.errors'] = errors_stub

from fetal_ai.routes import router


class MemoryMedia:
    def __init__(self):
        self.docs = {}

    def find_one(self, query, projection=None):
        doc = self.docs.get(query['_id'])
        if doc and all(doc.get(k) == v for k, v in query.items() if '.' not in k):
            return deepcopy(doc)
        return None

    def find(self, query, projection=None):
        return [deepcopy(doc) for doc in self.docs.values()
                if 'chamber_annotation_history' in doc]

    def update_one(self, query, update, upsert=False):
        doc = self.docs.get(query['_id'])
        if doc is None and upsert:
            doc = self.docs.setdefault(query['_id'], {'_id': query['_id']})
        if doc is None or any(doc.get(k) != v for k, v in query.items() if '.' not in k and k != '_id' and k in doc):
            return SimpleNamespace(matched_count=0)
        for key, condition in query.items():
            if key == 'chamber_contour_history.supersedes':
                # Mongo's $nin guard lets only one concurrent correction replace a tracing.
                superseded_ids = set(condition.get('$nin', []))
                if any(row.get('supersedes') in superseded_ids for row in doc.get('chamber_contour_history', [])):
                    return SimpleNamespace(matched_count=0)
            if key == 'chamber_contour_history.measurement_id' and not any(row.get('measurement_id') == condition for row in doc.get('chamber_contour_history', [])):
                return SimpleNamespace(matched_count=0)
        doc.update(deepcopy(update.get('$set', {})))
        for key, value in update.get('$push', {}).items():
            items = value.get('$each', [value])
            doc.setdefault(key, []).extend(deepcopy(items))
        return SimpleNamespace(matched_count=1)


class Connection:
    def close(self):
        pass


class PersistenceIntegrationTests(unittest.TestCase):
    def test_confirmed_region_dispatches_to_gated_five_class_model(self):
        self.check_four_chamber_dispatch(automatic=False)

    def test_unique_source_label_selects_panel_automatically(self):
        self.check_four_chamber_dispatch(automatic=True)

    def check_four_chamber_dispatch(self, automatic):
        import numpy as np
        import sqlite3

        app = FastAPI(); app.include_router(router)
        pixels = np.arange(40 * 40, dtype=np.float32).reshape(40, 40) % 255
        labels = np.zeros((24, 24), dtype=np.uint8)
        labels[4:8, 4:8], labels[4:8, 12:16] = 1, 2
        labels[12:16, 4:8], labels[12:16, 12:16] = 3, 4
        overlay = 'data:image/png;base64,c3ludGhldGlj'
        inference_result = {
            'labels': labels, 'model_name': 'Synthetic test U-Net', 'version': 'synthetic-checkpoint',
            'channel_pixel_counts': {str(i): int(np.count_nonzero(labels == i)) for i in range(5)},
            'anatomical_channels': {'0': 'Background', '1': 'Left ventricle', '2': 'Right ventricle',
                                    '3': 'Left atrium', '4': 'Right atrium'},
            'anatomical_pixel_counts': {'Left ventricle': 16, 'Right ventricle': 16,
                                        'Left atrium': 16, 'Right atrium': 16},
            'area_ratios': {'LV/RV area ratio': 1.0, 'LA/RA area ratio': 1.0},
            'quality_control': {'measurements_eligible': True, 'flags': []},
            'diagnostics': {'overlay': overlay}, 'verified': False,
        }
        item = {'id': 72, 'patient_id': 'test-patient', 'visit_id': 'test-visit',
                'url': '/uploads/test.png', 'manual_view': 'Four-chamber view'}
        conn = sqlite3.connect(':memory:', check_same_thread=False)
        conn.row_factory = sqlite3.Row
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                query = '' if automatic else '?single_four_chamber=true&region_id=2'
                response = await client.post('/api/fetal-ai/images/72/analyse' + query)
                self.assertEqual(response.status_code, 200, response.text)
                montage = response.json()['data']['montage']
                self.assertEqual(montage.get('confirmed_four_chamber'), None if automatic else {
                    'region_id': 2, 'bounds': [8, 8, 24, 24], 'source': 'manual confirmation'})
                result = montage['chamber_segmentation']
                self.assertEqual(result['model_name'], 'Synthetic test U-Net')
                self.assertEqual(result['region_id'], 2)
                self.assertEqual(result['bounds'], [8, 8, 24, 24])
                self.assertEqual(result['channel_pixel_counts']['1'], 16)
                self.assertFalse(result['verified'])
                self.assertTrue(result['mask_id'])
                self.assertEqual(result['image_id'], 72)
                self.assertEqual(set(result['pair_overlays']), {'ventricular-area', 'atrial-area'})
                self.assertNotEqual(result['pair_overlays']['ventricular-area'], result['pair_overlays']['atrial-area'])

        with patch.dict('os.environ', {'ECHO_FETAL_CHAMBER_MODEL_MANIFEST': '/test/model-manifest.json'}, clear=True), \
             patch('fetal_ai.routes.record', return_value=(conn, item, 'test.png')), \
             patch('fetal_ai.routes.load_image', return_value=(pixels, {'width': 40, 'height': 40, 'format': 'PNG'})), \
             patch('fetal_ai.montage.analyse_montage', return_value={'version': 6, 'regions': [{'id': 2, 'bounds': [8, 8, 24, 24], 'view': 'Four-chamber view' if automatic else None}], 'measurements': []}), \
             patch('fetal_ai.inference.focus_segmentation', return_value={'status': 'not run'}), \
             patch('fetal_ai.chamber_segmentation.segment_reviewed_chambers', return_value=inference_result) as infer, \
             patch('fetal_ai.chamber_segmentation.segment_unlabelled', side_effect=AssertionError('DPC must not run')), \
             patch('fetal_ai.longitudinal.database', return_value=None):
            asyncio.run(run())
            infer.assert_called_once()
            np.testing.assert_array_equal(infer.call_args.args[0], pixels[8:32, 8:32])

    def test_focus_chamber_annotation_save_edit_review_refresh_and_export(self):
        import zipfile
        from pathlib import Path
        from PIL import Image
        import numpy as np

        app = FastAPI(); app.include_router(router)
        store = SimpleNamespace(media=MemoryMedia())
        item = {'id': 71, 'patient_id': 'synthetic-patient', 'visit_id': 'synthetic-visit'}
        source_pixels = np.arange(32 * 32, dtype=np.uint8).reshape(32, 32)
        analysis = {'metadata': {'width': 32, 'height': 32},
                    'montage': {'regions': [{'id': 1, 'bounds': [0, 0, 32, 32]}]},
                    'measurements': []}
        store.media.docs[71] = {'_id': 71, 'patient_id': 'synthetic-patient',
                                'visit_id': 'synthetic-visit',
                                'identity': {'pregnancy': 'test-pregnancy', 'fetus': 'A'}}
        contours = {
            'Left ventricle': [[4, 4], [9, 4], [9, 9], [4, 9]],
            'Right ventricle': [[18, 4], [23, 4], [23, 9], [18, 9]],
            'Left atrium': [[4, 18], [9, 18], [9, 23], [4, 23]],
            'Right atrium': [[18, 18], [23, 18], [23, 23], [18, 23]],
        }
        reviewers = {'test-clinician': hashlib.sha256(b'test-token').hexdigest()}

        async def run(archive_path):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                endpoint = '/api/fetal-ai/images/71/chamber-annotations'
                auth = {'Authorization': 'Bearer test-token'}
                body = {'region_id': 1, 'anatomical_view': 'Four-chamber view',
                        'cardiac_phase': 'diastole', 'contours': contours,
                        'source_dataset': 'FOCUS', 'source_license': 'CC-BY-4.0',
                        'source_image_id': 'testing/images/001.png', 'reason': 'synthetic workflow fixture'}
                denied = await client.post(endpoint, json=body)
                self.assertEqual(denied.status_code, 401)
                created = await client.post(endpoint, headers=auth, json=body)
                self.assertEqual(created.status_code, 200, created.text)
                annotation_id = created.json()['data']['annotation_id']
                self.assertEqual(created.json()['data']['review_status'], 'pending')
                retrieved = await client.get(endpoint, headers=auth)
                self.assertEqual(retrieved.status_code, 200)
                self.assertEqual(retrieved.json()['data']['annotations'][0]['annotation_id'], annotation_id)
                self.assertTrue(retrieved.json()['data']['annotations'][0]['mask_preview'].startswith('data:image/png;base64,'))
                decision = {'state': 'approved', 'reason': 'synthetic reviewer approval'}
                denied_review = await client.post(f'{endpoint}/{annotation_id}/review', json=decision)
                self.assertEqual(denied_review.status_code, 401)
                approved = await client.post(f'{endpoint}/{annotation_id}/review', headers=auth, json=decision)
                self.assertEqual(approved.status_code, 200, approved.text)
                refreshed = await client.get(endpoint, headers=auth)
                self.assertEqual(refreshed.json()['data']['annotations'][0]['review']['state'], 'approved')
                self.assertEqual(refreshed.json()['data']['annotations'][0]['review']['reviewer'], 'test-clinician')
                exported = await client.get('/api/fetal-ai/chamber-training/export', headers=auth)
                self.assertEqual(exported.status_code, 200, exported.text)
                with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
                    manifest = json.loads(archive.read('dataset.json'))
                    self.assertEqual(len(manifest['samples']), 1)
                    self.assertEqual(manifest['samples'][0]['source_image_id'], 'testing/images/001.png')
                    mask = np.asarray(Image.open(io.BytesIO(archive.read(manifest['samples'][0]['mask']))))
                    self.assertEqual(set(np.unique(mask)), set(range(5)))
                corrected_contours = {**contours, 'Left ventricle': [[5, 4], [10, 4], [10, 9], [5, 9]]}
                correction = await client.post(endpoint, headers=auth, json={
                    **body, 'contours': corrected_contours, 'supersedes': annotation_id,
                    'reason': 'synthetic annotation correction',
                })
                self.assertEqual(correction.status_code, 200, correction.text)
                revisions = (await client.get(endpoint, headers=auth)).json()['data']['annotations']
                self.assertEqual(sum(entry['current'] for entry in revisions), 1)
                self.assertEqual(revisions[-1]['review_status'], 'pending')
                self.assertEqual((await client.get('/api/fetal-ai/chamber-training/export', headers=auth)).status_code, 404)

        with tempfile.TemporaryDirectory() as folder:
            archive_path = Path(folder) / 'focus.zip'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                from PIL import Image as PILImage
                image_data = io.BytesIO(); PILImage.fromarray(source_pixels).save(image_data, format='PNG')
                archive.writestr('testing/images/001.png', image_data.getvalue())
            with patch.dict('os.environ', {'ECHO_FETAL_REVIEWERS': json.dumps(reviewers),
                                           'ECHO_FOCUS_DATASET_ARCHIVE': str(archive_path),
                                           'ECHO_FOCUS_REVIEW_DB': str(Path(folder) / 'review.sqlite3')}), \
                 patch('fetal_ai.focus_review.patient_groups', return_value=({'testing/images/001.png': 'synthetic-group'}, {})), \
                 patch('fetal_ai.routes.record', return_value=(Connection(), item, 'synthetic.png')), \
                 patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis), \
                 patch('fetal_ai.image_processing.load_image', return_value=(source_pixels.astype(np.float32),
                      {'width': 32, 'height': 32, 'format': 'PNG'})), \
                 patch('fetal_ai.longitudinal.database', return_value=store):
                asyncio.run(run(archive_path))

    def test_numbered_chamber_class_review_is_authenticated_and_fetus_scoped(self):
        import base64
        import numpy as np
        from PIL import Image
        from fetal_ai.chamber_segmentation import assess_prediction_quality
        app = FastAPI()
        app.include_router(router)
        store = SimpleNamespace(media=MemoryMedia())
        item = {'id': 7, 'patient_id': 'patient', 'visit_id': 'visit'}
        buf = io.BytesIO()
        # Reproduce the observed DPC case: every edge pixel has ID 0,
        # but the unverified default interprets class 4 as background.
        label_fixture = np.zeros((8, 8), dtype=np.uint8)
        label_fixture[2, 2], label_fixture[2, 3] = 1, 2
        label_fixture[3, 2], label_fixture[3, 3] = 3, 4
        Image.fromarray(label_fixture).save(buf, format='PNG')
        analysis = {'montage': {'chamber_segmentation': {
            'label_map': base64.b64encode(buf.getvalue()).decode(), 'mask_id': 'synthetic-mask',
            'region_id': 2, 'version': 'synthetic', 'background_channel': 4,
            'quality_control': assess_prediction_quality(label_fixture, 4),
        }}, 'measurements': []}
        reviewers = {'clinician': hashlib.sha256(b'test-token').hexdigest()}
        classes = {'Background': 0, 'Left ventricle': 1, 'Right ventricle': 2, 'Left atrium': 3, 'Right atrium': 4}
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                base = '/api/fetal-ai/images/7'
                auth = {'Authorization': 'Bearer test-token'}
                body = {'classes': classes, 'mask_id': 'synthetic-mask', 'reason': 'synthetic review'}
                self.assertEqual((await client.post(base + '/chamber-classes/review', json=body)).status_code, 401)
                await client.put(base + '/fetus', headers=auth, json={'pregnancy': 'P', 'fetus': 'A', 'reason': 'test'})
                invalid = {**classes, 'Right atrium': 1}
                self.assertEqual((await client.post(base + '/chamber-classes/review', headers=auth, json={**body, 'classes': invalid})).status_code, 422)
                self.assertFalse(analysis['montage']['chamber_segmentation']['quality_control']['measurements_eligible'])
                bad_labels = label_fixture.copy()
                bad_labels[0, 0] = 1  # A genuine foreground edge still fails QC.
                bad_file = io.BytesIO()
                Image.fromarray(bad_labels).save(bad_file, format='PNG')
                analysis['montage']['chamber_segmentation']['label_map'] = base64.b64encode(bad_file.getvalue()).decode()
                self.assertEqual((await client.post(base + '/chamber-classes/review', headers=auth, json=body)).status_code, 422)
                analysis['montage']['chamber_segmentation']['label_map'] = base64.b64encode(buf.getvalue()).decode()
                result = await client.post(base + '/chamber-classes/review', headers=auth, json=body)
                self.assertEqual(result.status_code, 200, result.text)
                refreshed = (await client.get(base)).json()['data']['montage']['chamber_segmentation']
                self.assertEqual(refreshed['background_channel'], 0)
                self.assertTrue(refreshed['quality_control']['measurements_eligible'])
                self.assertEqual(refreshed['anatomical_channels']['1'], 'Left ventricle')
                self.assertEqual(refreshed['anatomical_pixel_counts']['Left ventricle'], 1)
                self.assertEqual(set(refreshed['pair_overlays']), {'ventricular-area', 'atrial-area'})
                first_pair_overlays = dict(refreshed['pair_overlays'])
                self.assertEqual(refreshed['review_action'], 'identify')
                rows = (await client.get(base + '/scientific-dataset')).json()['data']
                self.assertEqual(len(rows), 4)
                self.assertTrue(all(row['value'] == 1 and row['unit'] == 'pixels²' and not row['verified'] for row in rows))
                corrected_classes = {**classes, 'Left ventricle': 2, 'Right ventricle': 1}
                corrected = await client.post(base + '/chamber-classes/review', headers=auth,
                                              json={**body, 'classes': corrected_classes, 'reason': 'corrected synthetic review'})
                self.assertEqual(corrected.status_code, 200, corrected.text)
                self.assertEqual(len((await client.get(base + '/scientific-dataset')).json()['data']), 4)
                refreshed = (await client.get(base)).json()['data']['montage']['chamber_segmentation']
                self.assertEqual(refreshed['anatomical_channels']['2'], 'Left ventricle')
                self.assertEqual(refreshed['mapping_source'], 'Image-specific authenticated reviewer correction')
                self.assertEqual(set(refreshed['pair_overlays']), {'ventricular-area', 'atrial-area'})
                self.assertNotEqual(refreshed['pair_overlays']['ventricular-area'], first_pair_overlays['ventricular-area'])
                self.assertEqual(refreshed['pair_overlays']['atrial-area'], first_pair_overlays['atrial-area'])
                rejected = await client.post(base + '/chamber-classes/review', headers=auth,
                                             json={'action': 'reject', 'mask_id': 'synthetic-mask', 'reason': 'synthetic rejected mask'})
                self.assertEqual(rejected.status_code, 200, rejected.text)
                rows = (await client.get(base + '/scientific-dataset')).json()['data']
                self.assertEqual({row['verification_status'] for row in rows}, {'rejected'})
                refreshed = (await client.get(base)).json()['data']['montage']['chamber_segmentation']
                self.assertEqual(refreshed['pair_overlays'], {})
                self.assertIsNone(refreshed.get('area_ratios'))
                await client.put(base + '/fetus', headers=auth, json={'pregnancy': 'P', 'fetus': 'B', 'reason': 'test'})
                self.assertEqual((await client.get(base + '/scientific-dataset')).json()['data'], [])
        with patch.dict('os.environ', {'ECHO_FETAL_REVIEWERS': json.dumps(reviewers)}), \
             patch('fetal_ai.routes.record', return_value=(Connection(), item, 'synthetic.png')), \
             patch('fetal_ai.routes.load_image', return_value=(np.full((8, 8), 100, dtype=np.uint8), {'width':8,'height':8})), \
             patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis), \
             patch('fetal_ai.longitudinal.database', return_value=store):
            asyncio.run(run())

    def test_authenticated_lifecycle_and_fetus_isolation(self):
        app = FastAPI()
        app.include_router(router)
        store = SimpleNamespace(media=MemoryMedia())
        if uri := os.getenv('ECHO_TEST_MONGO_URI'):
            from pymongo import MongoClient
            from uuid import uuid4
            mongo = MongoClient(uri, serverSelectionTimeoutMS=3000)
            self.addCleanup(mongo.close)
            store = mongo['echo_test_' + uuid4().hex]
            self.addCleanup(mongo.drop_database, store.name)
        item = {'id': 7, 'patient_id': 'patient', 'visit_id': 'visit'}
        analysis = {'metadata': {'format': 'DICOM', 'width': 100, 'height': 100,
                    'spatial_regions': [{'bounds': [0, 0, 99, 99], 'mm_per_pixel_xy': [0.5, 0.5]}]},
                    'montage': {'regions': [{'id': 1, 'bounds': [0, 0, 100, 100]}]}, 'measurements': []}
        reviewers = {'clinician': hashlib.sha256(b'test-token').hexdigest()}

        async def run():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
                auth = {'Authorization': 'Bearer test-token'}
                base = '/api/fetal-ai/images/7'
                async def assign(fetus):
                    response = await client.put(base + '/fetus', headers=auth, json={'pregnancy': 'preg', 'fetus': fetus, 'reason': 'test assignment'})
                    self.assertEqual(response.status_code, 200, response.text)
                await assign('A')
                panel = await client.put(base + '/panels/1/review', headers=auth, json={'view': 'Four-chamber view', 'reason': 'checked panel'})
                self.assertEqual(panel.status_code, 200, panel.text)
                panel = await client.put(base + '/panels/1/review', headers=auth, json={'view': 'Five-chamber view', 'reason': 'corrected panel'})
                self.assertEqual(panel.status_code, 200, panel.text)
                body = {'chamber': 'Left ventricle', 'points': [[5, 5], [15, 5], [15, 15], [5, 15]], 'region_id': 1, 'anatomical_view': 'Four-chamber view'}
                saved = await client.post(base + '/chamber-contour', headers=auth, json=body)
                self.assertEqual(saved.status_code, 200, saved.text)
                original = saved.json()['data']['measurement_id']
                rejected = await client.post(base + f'/measurements/{original}/review', json={'state': 'approved', 'reason': 'no credential'})
                self.assertEqual(rejected.status_code, 401)
                approved = await client.post(base + f'/measurements/{original}/review', headers=auth, json={'state': 'approved', 'reason': 'reviewed'})
                self.assertEqual(approved.status_code, 200, approved.text)
                corrected = await client.post(base + '/chamber-contour', headers=auth, json={**body, 'points': [[5, 5], [17, 5], [17, 15], [5, 15]], 'supersedes': original, 'reason': 'adjusted boundary'})
                self.assertEqual(corrected.status_code, 200, corrected.text)
                revised = corrected.json()['data']['measurement_id']
                decision = await client.post(base + f'/measurements/{revised}/review', headers=auth, json={'state': 'rejected', 'reason': 'needs redraw'})
                self.assertEqual(decision.status_code, 200, decision.text)
                history = (await client.get(base + '/measurements/review-history', headers=auth)).json()['data']
                self.assertEqual(len(history['measurements']), 2)
                self.assertEqual(history['measurements'][1]['supersedes'], original)
                self.assertEqual(history['measurements'][1]['reason'], 'adjusted boundary')
                self.assertEqual([row['state'] for row in history['reviews']], ['approved', 'rejected'])
                self.assertEqual(history['reviews'][0]['reviewer'], 'clinician')
                panel_history = (await client.get(base + '/panels/reviews', headers=auth)).json()['data']
                self.assertEqual([row['view'] for row in panel_history], ['Four-chamber view', 'Five-chamber view'])
                self.assertEqual(panel_history[-1]['reason'], 'corrected panel')
                rows = (await client.get(base + '/scientific-dataset')).json()['data']
                self.assertEqual([row['measurement_id'] for row in rows], [revised])
                csv_rows = list(csv.DictReader(io.StringIO((await client.get(base + '/scientific-dataset?format=csv')).text)))
                self.assertEqual(csv_rows[0]['measurement_id'], revised)
                pair = {'heart': [[5, 5], [10, 5], [10, 10], [5, 10]],
                        'thorax': [[2, 2], [20, 2], [20, 20], [2, 20]],
                        'region_id': 1, 'anatomical_view': 'Four-chamber view'}
                saved_pair = await client.post(base + '/contours', headers=auth, json=pair)
                self.assertEqual(saved_pair.status_code, 200, saved_pair.text)
                ids = saved_pair.json()['data']['measurement_ids']
                correction = {**pair, 'supersedes': ids, 'reason': 'second tracing'}
                first, second = await asyncio.gather(*(
                    client.post(base + '/contours', headers=auth, json=correction) for _ in range(2)
                )) if os.getenv('ECHO_TEST_MONGO_URI') else (
                    await client.post(base + '/contours', headers=auth, json=correction), None)
                if second is not None:
                    self.assertEqual(sorted([first.status_code, second.status_code]), [200, 409])
                else:
                    self.assertEqual(first.status_code, 200, first.text)
                rows = (await client.get(base + '/scientific-dataset')).json()['data']
                self.assertEqual(len(rows), 4)
                self.assertTrue(set(ids).isdisjoint(row['measurement_id'] for row in rows))
                chamber_pair = {
                    'pair': 'ventricles', 'first': [[10, 10], [20, 10], [20, 20], [10, 20]],
                    'second': [[30, 10], [50, 10], [50, 20], [30, 20]],
                    'region_id': 1, 'anatomical_view': 'Four-chamber view', 'cardiac_phase': 'diastole',
                }
                measured = await client.post(base + '/chamber-area-comparison', headers=auth, json=chamber_pair)
                self.assertEqual(measured.status_code, 200, measured.text)
                chamber_result = measured.json()['data']
                self.assertEqual(chamber_result['ratio_name'], 'LV/RV area ratio')
                self.assertEqual(chamber_result['ratio'], 0.5)
                self.assertTrue(all(row['unit'] == 'mm²' for row in chamber_result['measurements'][:2]))
                self.assertTrue(all(row['calibration'] for row in chamber_result['measurements'][:2]))
                saved_rows = (await client.get(base + '/scientific-dataset')).json()['data']
                saved_chamber_pair = [row for row in saved_rows if row['name'] in {
                    'Left ventricle area', 'Right ventricle area', 'LV/RV area ratio'}
                    and row['cardiac_phase'] == 'diastole']
                self.assertEqual(len(saved_chamber_pair), 3)
                self.assertTrue(all(row['unit'] in {'mm²', 'ratio'} for row in saved_chamber_pair))
                atria = await client.post(base + '/chamber-area-comparison', headers=auth,
                                         json={**chamber_pair, 'pair': 'atria'})
                self.assertEqual(atria.status_code, 200, atria.text)
                self.assertEqual(atria.json()['data']['ratio_name'], 'LA/RA area ratio')
                self.assertEqual(atria.json()['data']['ratio'], 0.5)
                from fetal_ai.montage import LANDMARK_VIEWS
                fixture_ids = set()
                for label, views in LANDMARK_VIEWS.items():
                    if label == 'Cardiac axis angle':
                        continue
                    calipers = {'start': [10, 10], 'end': [16, 18], 'label': label,
                                'region_id': 1, 'anatomical_view': sorted(views)[0],
                                'cardiac_phase': 'diastole'}
                    measured = await client.post(base + '/landmark-distance', headers=auth, json=calipers)
                    self.assertEqual(measured.status_code, 200, measured.text)
                    row = measured.json()['data']
                    self.assertEqual((row['value'], row['unit']), (5, 'mm'))
                    mid = row['measurement_id']
                    fixture_ids.add(mid)
                    approved = await client.post(base + f'/measurements/{mid}/review', headers=auth,
                                                 json={'state': 'approved', 'reason': 'Synthetic QA only'})
                    self.assertEqual(approved.status_code, 200, approved.text)
                refreshed = (await client.get(base + '/scientific-dataset')).json()['data']
                confirmed = {row['measurement_id']: row for row in refreshed if row['verification_status'] == 'approved'}
                self.assertTrue(fixture_ids <= confirmed.keys())
                self.assertTrue(all(confirmed[mid]['annotation_coordinates'] == [[10, 10], [16, 18]]
                                    for mid in fixture_ids))
                exported = await client.get(base + '/scientific-dataset?format=csv')
                exported_ids = {row['measurement_id'] for row in csv.DictReader(io.StringIO(exported.text))}
                self.assertTrue(fixture_ids <= exported_ids)
                await assign('B')
                self.assertEqual((await client.get(base + '/measurements/review-history', headers=auth)).json()['data']['measurements'], [])
                self.assertEqual((await client.get(base + '/panels/reviews', headers=auth)).json()['data'], [])
                self.assertEqual((await client.get(base + '/scientific-dataset')).json()['data'], [])
                b_csv = list(csv.DictReader(io.StringIO((await client.get(base + '/scientific-dataset?format=csv')).text)))
                self.assertEqual(b_csv, [])
                saved_b = await client.post(base + '/chamber-contour', headers=auth, json={**body, 'chamber': 'Right ventricle'})
                self.assertEqual(saved_b.status_code, 200, saved_b.text)
                self.assertEqual([row['fetus_id'] for row in (await client.get(base + '/scientific-dataset')).json()['data']], ['B'])
                forbidden = await client.post(base + f'/measurements/{revised}/review', headers=auth, json={'state': 'approved', 'reason': 'wrong fetus'})
                self.assertEqual(forbidden.status_code, 404)
                await assign('A')
                self.assertEqual(len((await client.get(base + '/measurements/review-history', headers=auth)).json()['data']['measurements']), 14 + len(fixture_ids))

        with patch.dict('os.environ', {'ECHO_FETAL_REVIEWERS': json.dumps(reviewers)}), \
             patch('fetal_ai.routes.record', return_value=(Connection(), item, '')), \
             patch('fetal_ai.routes.init_tables'), patch('fetal_ai.routes.response', return_value=analysis), \
             patch('fetal_ai.longitudinal.database', return_value=store):
            asyncio.run(run())
