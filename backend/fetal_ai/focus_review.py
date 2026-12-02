"""Review public FOCUS images directly from the archive, outside patient records."""
import base64
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

import numpy as np
from fastapi import APIRouter, Header, HTTPException, Query
from PIL import Image
from pydantic import BaseModel, Field
from typing import Literal

from .chamber_annotations import CLASS_MAPPING, mask_preview_data_url, rasterize_chamber_contours
from .evaluate_focus_external import FOCUS_MD5, open_archive

router = APIRouter(prefix='/chamber-training')
SOURCE_URL = 'https://zenodo.org/records/14597550'


def archive_path():
    path = Path(os.environ.get('ECHO_FOCUS_DATASET_ARCHIVE') or '~/echo-ai-models/FOCUS-dataset.zip').expanduser()
    if not path.is_file():
        raise HTTPException(503, 'The FOCUS source archive is unavailable')
    return path


@lru_cache(maxsize=4)
def _archive_images(path, size, mtime_ns):
    with open_archive(path) as source:
        return tuple(sorted(
            name for name in source.namelist()
            if name.count('/') == 2 and name.split('/')[0] in ('training', 'validation', 'testing')
            and '/images/' in name and name.endswith('.png')
        ))


def archive_images(path):
    try:
        stat = path.stat()
        return _archive_images(path, stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError, BadZipFile) as exc:
        raise HTTPException(503, 'The FOCUS archive failed its official checksum or could not be read') from exc


def source_image(path, source_id):
    if source_id not in archive_images(path):
        raise HTTPException(404, 'FOCUS image not found in the verified archive')
    with ZipFile(path) as archive:
        content = archive.read(source_id)
    with Image.open(BytesIO(content)) as image:
        pixels = np.asarray(image.convert('L'))
    return content, pixels


def patient_groups():
    """Read a locally provisioned, source-backed mapping of image paths to patient groups."""
    path = Path(os.environ.get('ECHO_FOCUS_PATIENT_GROUPS') or archive_path().with_name('focus-patient-groups.json')).expanduser()
    if not path.is_file():
        return {}, None
    try:
        spec = json.loads(path.read_text())
        groups = spec['groups']
        if (spec['archive_md5'] != FOCUS_MD5 or not isinstance(groups, dict) or not groups
                or any(not isinstance(spec.get(key), str) or not spec[key].strip()
                       for key in ('verified_by', 'evidence_reference'))
                or any(not isinstance(value, str) or not value.strip() or value != value.strip()
                       for value in groups.values())):
            raise ValueError('Invalid grouping evidence')
        if not groups.keys() <= set(archive_images(archive_path())):
            raise ValueError('Unknown FOCUS source image path in patient grouping')
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(503, 'FOCUS patient grouping evidence is invalid') from exc
    provenance = {key: spec[key] for key in ('archive_md5', 'verified_by', 'evidence_reference')}
    return groups, provenance


def review_store():
    path = Path(os.environ.get('ECHO_FOCUS_REVIEW_DB') or archive_path().with_name('focus-chamber-review.sqlite3')).expanduser()
    conn = sqlite3.connect(path)
    try:
        conn.execute('CREATE TABLE IF NOT EXISTS source_reviews (source_id TEXT PRIMARY KEY, history TEXT NOT NULL)')
        return conn
    except sqlite3.Error:
        conn.close()
        raise


def read_history(conn, source_id):
    row = conn.execute('SELECT history FROM source_reviews WHERE source_id = ?', (source_id,)).fetchone()
    return json.loads(row[0]) if row else []


def write_history(conn, source_id, history):
    conn.execute('INSERT INTO source_reviews VALUES (?, ?) ON CONFLICT(source_id) DO UPDATE SET history = excluded.history',
                 (source_id, json.dumps(history)))


def status(history):
    if not history:
        return 'unreviewed'
    decisions = history[-1]['decisions']
    return decisions[-1]['state'] if decisions else 'pending'


def review_identity(authorization):
    from .routes import reviewer_identity
    return reviewer_identity(authorization)


class Draft(BaseModel):
    contours: dict[str, list[tuple[int, int]]]
    anatomical_view: Literal['Four-chamber view']
    cardiac_phase: Literal['systole', 'diastole', 'unknown'] = 'unknown'
    reason: str = Field(min_length=1, max_length=1000)
    supersedes: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')


class Decision(BaseModel):
    state: Literal['approved', 'rejected']
    reason: str = Field(min_length=1, max_length=1000)


@router.get('/batch')
def batch(split: Literal['training', 'validation', 'testing'] = 'training',
          offset: int = Query(0, ge=0), authorization: str | None = Header(None)):
    review_identity(authorization)
    names = [name for name in archive_images(archive_path()) if name.startswith(split + '/')]
    groups, _ = patient_groups()
    with closing(review_store()) as conn:
        images = [{'source_image_id': name, 'status': status(read_history(conn, name)),
                   'patient_group_verified': name in groups} for name in names[offset:offset + 10]]
    return {'images': images, 'total': len(names), 'offset': offset}


@router.get('/source')
def get_source(source_id: str, authorization: str | None = Header(None)):
    review_identity(authorization)
    content, pixels = source_image(archive_path(), source_id)
    groups, _ = patient_groups()
    height, width = pixels.shape
    with closing(review_store()) as conn:
        history = read_history(conn, source_id)
    for annotation in history:
        if annotation['contours']:
            labels = rasterize_chamber_contours(annotation['contours'], annotation['image_size'], annotation['bounds'])
            annotation['mask_preview'] = mask_preview_data_url(labels)
    return {'source_image_id': source_id, 'dataset_url': SOURCE_URL,
            'image_url': 'data:image/png;base64,' + base64.b64encode(content).decode('ascii'),
            'width': width, 'height': height, 'patient_group_verified': source_id in groups,
            'history': history}


@router.put('/source')
def save_draft(body: Draft, source_id: str, authorization: str | None = Header(None)):
    reviewer = review_identity(authorization)
    if not body.reason.strip():
        raise HTTPException(422, 'Enter an annotation reason')
    _, pixels = source_image(archive_path(), source_id)
    height, width = pixels.shape
    bounds = [0, 0, width, height]
    try:
        if any(len(points) > 300 for points in body.contours.values()):
            raise ValueError('Use at most 300 points per structure')
        mask = rasterize_chamber_contours(body.contours, (width, height), bounds)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    event = {'annotation_id': uuid4().hex, 'supersedes': body.supersedes,
             'source_image_id': source_id, 'source_dataset': 'FOCUS', 'source_license': 'CC-BY-4.0',
             'source_url': SOURCE_URL, 'archive_md5': FOCUS_MD5, 'anatomical_view': body.anatomical_view,
             'cardiac_phase': body.cardiac_phase, 'class_mapping': CLASS_MAPPING, 'contours': body.contours,
             'image_size': [width, height], 'bounds': bounds, 'reviewer': reviewer,
             'timestamp': datetime.now(timezone.utc).isoformat(), 'reason': body.reason.strip(), 'decisions': []}
    with closing(review_store()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        history = read_history(conn, source_id)
        if body.supersedes != (history[-1]['annotation_id'] if history else None):
            raise HTTPException(409, 'The annotation changed. Reload this image before editing.')
        write_history(conn, source_id, [*history, event])
    return {**event, 'mask_preview': mask_preview_data_url(mask)}


@router.post('/source/review')
def review_draft(body: Decision, source_id: str, annotation_id: str | None = None,
                 authorization: str | None = Header(None)):
    reviewer = review_identity(authorization)
    if not body.reason.strip():
        raise HTTPException(422, 'Enter a review reason')
    if source_id not in archive_images(archive_path()):
        raise HTTPException(404, 'FOCUS image not found in the verified archive')
    event = {'state': body.state, 'reason': body.reason.strip(), 'reviewer': reviewer,
             'timestamp': datetime.now(timezone.utc).isoformat()}
    with closing(review_store()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        history = read_history(conn, source_id)
        if not history and annotation_id is None and body.state == 'rejected':
            history.append({'annotation_id': uuid4().hex, 'source_image_id': source_id,
                            'source_dataset': 'FOCUS', 'source_license': 'CC-BY-4.0',
                            'source_url': SOURCE_URL, 'archive_md5': FOCUS_MD5,
                            'reviewer': reviewer, 'timestamp': event['timestamp'],
                            'reason': event['reason'], 'cardiac_phase': 'unknown',
                            'contours': {}, 'decisions': []})
        elif (not history or history[-1]['annotation_id'] != annotation_id
              or (body.state == 'approved' and not history[-1]['contours'])):
            raise HTTPException(409, 'Only the current saved mask can be approved or rejected')
        history[-1]['decisions'].append(event)
        write_history(conn, source_id, history)
    return event


def approved_batch_rows(groups):
    if not groups:
        return
    path = archive_path()
    with closing(review_store()) as conn, conn:
        conn.execute('BEGIN')
        for source_id in groups:
            history = read_history(conn, source_id)
            if status(history) == 'approved':
                annotation = history[-1]
                _, pixels = source_image(path, source_id)
                yield annotation, annotation['decisions'][-1], pixels
