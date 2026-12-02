"""Exercise the FOCUS review workflow with isolated non-clinical fixtures."""
import asyncio
from hashlib import md5, sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI
import httpx
import numpy as np
from PIL import Image

from fetal_ai.routes import router


class FocusReviewBatchTests(unittest.TestCase):
    def test_review_history_and_grouped_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path = root / 'focus.zip'
            groups_path = root / 'groups.json'
            with ZipFile(archive_path, 'w') as archive:
                for index in range(1, 12):
                    image = BytesIO()
                    Image.fromarray(np.full((32, 32), index, dtype=np.uint8)).save(image, format='PNG')
                    archive.writestr(f'training/images/{index:03}.png', image.getvalue())
            checksum = md5(archive_path.read_bytes()).hexdigest()
            env = {'ECHO_FOCUS_DATASET_ARCHIVE': str(archive_path),
                   'ECHO_FOCUS_PATIENT_GROUPS': str(groups_path),
                   'ECHO_FOCUS_REVIEW_DB': str(root / 'review.sqlite3'),
                   'ECHO_FETAL_REVIEWERS': json.dumps({'fixture-reviewer': sha256(b'fixture-token').hexdigest()})}
            with patch.dict('os.environ', env), patch('fetal_ai.focus_review.FOCUS_MD5', checksum), \
                    patch('fetal_ai.evaluate_focus_external.FOCUS_MD5', checksum), \
                    patch('fetal_ai.longitudinal.database', return_value=None):
                asyncio.run(self.run_requests(groups_path, checksum))

    async def run_requests(self, groups_path, checksum):
        app = FastAPI()
        app.include_router(router)
        base = '/api/fetal-ai/chamber-training'
        auth = {'Authorization': 'Bearer fixture-token'}
        source = 'training/images/001.png'
        query = {'source_id': source}
        contours = {
            name: [[x, y], [x + 4, y], [x + 4, y + 4], [x, y + 4]]
            for name, (x, y) in zip(('Left ventricle', 'Right ventricle', 'Left atrium', 'Right atrium'),
                                    ((4, 4), (18, 4), (4, 18), (18, 18)))
        }
        draft = {'contours': contours, 'anatomical_view': 'Four-chamber view', 'reason': 'Synthetic tracing fixture'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            denied = await client.get(base + '/batch')
            self.assertEqual(denied.status_code, 401)
            batch = (await client.get(base + '/batch', headers=auth)).json()
            self.assertEqual((len(batch['images']), batch['total']), (10, 11))
            self.assertEqual(batch['images'][0]['source_image_id'], source)
            self.assertFalse(batch['images'][0]['patient_group_verified'])
            page2 = await client.get(base + '/batch', params={'offset': 10}, headers=auth)
            self.assertEqual(len(page2.json()['images']), 1)
            opened = await client.get(base + '/source', params=query, headers=auth)
            self.assertEqual(opened.json()['width'], 32)
            self.assertTrue(opened.json()['image_url'].startswith('data:image/png;base64,'))
            denied = await client.put(base + '/source', params=query, json=draft)
            self.assertEqual(denied.status_code, 401)
            saved = await client.put(base + '/source', params=query, json=draft, headers=auth)
            self.assertEqual(saved.status_code, 200, saved.text)
            annotation = saved.json()
            self.assertEqual(annotation['decisions'], [])
            old_edit = await client.put(base + '/source', params=query, json=draft, headers=auth)
            self.assertEqual(old_edit.status_code, 409)
            review_path = base + '/source/review'
            review_query = {**query, 'annotation_id': annotation['annotation_id']}
            approval = {'state': 'approved', 'reason': 'Synthetic approval fixture'}
            denied = await client.post(review_path, params=review_query, json=approval)
            self.assertEqual(denied.status_code, 401)
            approved = await client.post(review_path, params=review_query, json=approval, headers=auth)
            self.assertEqual(approved.status_code, 200, approved.text)
            self.assertEqual((await client.get(base + '/export', headers=auth)).status_code, 404)
            groups_path.write_text(json.dumps({'archive_md5': checksum, 'verified_by': 'fixture',
                                               'evidence_reference': 'synthetic groups',
                                               'groups': {source: 'group-A', 'training/images/002.png': 'group-A'}}))
            exported = await client.get(base + '/export', headers=auth)
            self.assertEqual(exported.status_code, 200, exported.text if exported.status_code != 200 else '')
            with ZipFile(BytesIO(exported.content)) as archive:
                manifest = json.loads(archive.read('dataset.json'))
                sample, = manifest['samples']
                self.assertEqual(sample['patient_group_id'], 'group-A')
                self.assertEqual(sample['source_image_id'], source)
                self.assertEqual(manifest['patient_grouping']['archive_md5'], checksum)
                with Image.open(BytesIO(archive.read(sample['mask']))) as mask:
                    self.assertEqual(set(np.unique(mask)), set(range(5)))
            correction = await client.put(base + '/source', params=query,
                                          json={**draft, 'supersedes': annotation['annotation_id']}, headers=auth)
            self.assertEqual(correction.status_code, 200, correction.text)
            self.assertEqual((await client.post(review_path, params=review_query, json=approval,
                                               headers=auth)).status_code, 409)
            self.assertEqual((await client.get(base + '/export', headers=auth)).status_code, 404)
            reopened = (await client.get(base + '/source', params=query, headers=auth)).json()
            self.assertEqual(len(reopened['history']), 2)
            self.assertEqual(reopened['history'][0]['decisions'][0]['reviewer'], 'fixture-reviewer')
            self.assertFalse(reopened['history'][-1]['decisions'])
            rejected = await client.post(review_path, params={'source_id': 'training/images/002.png'},
                                         json={'state': 'rejected', 'reason': 'Test unusable image'}, headers=auth)
            self.assertEqual(rejected.status_code, 200, rejected.text)
            refreshed = (await client.get(base + '/batch', headers=auth)).json()
            self.assertEqual([item['status'] for item in refreshed['images'][:2]], ['pending', 'rejected'])
            self.assertEqual((await client.get(base + '/source', params={'source_id': '../outside.png'},
                                               headers=auth)).status_code, 404)
