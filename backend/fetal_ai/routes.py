"""Research analysis endpoints. They do not provide clinical authorization."""
import json
import os
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from typing import Literal
from .image_processing import load_image
from .quality_analysis import quality_stats

router = APIRouter(prefix='/api/fetal-ai', tags=['fetal research'])
VIEWS = ['Three-vessel view', 'Four-chamber view', 'Five-chamber view', 'Left ventricular outflow tract (LVOT)', 'Right ventricular outflow tract (RVOT)', 'Systemic veins', 'Ductal arch', 'Aortic arch', 'Venae cavae']

from .montage import LABELS

VIEWS = list(dict.fromkeys(VIEWS + [label for _, label in LABELS if label != "Abdominal view"]))

class Classification(BaseModel):
    view: str


def init_tables(conn):
    # Serialize the schema check and migration across simultaneous requests.
    conn.execute('BEGIN IMMEDIATE')
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS fetal_ai_analysis (
            media_id INTEGER PRIMARY KEY, manual_view TEXT NOT NULL DEFAULT '', quality_json TEXT,
            metadata_json TEXT, montage_json TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(media_id) REFERENCES media_records(id))''')
        columns = {row[1] for row in conn.execute('PRAGMA table_info(fetal_ai_analysis)').fetchall()}
        if 'montage_json' not in columns:
            conn.execute('ALTER TABLE fetal_ai_analysis ADD COLUMN montage_json TEXT')
        conn.execute("""CREATE TABLE IF NOT EXISTS fetal_ai_reviews (
            id INTEGER PRIMARY KEY, media_id INTEGER NOT NULL, scan_id INTEGER NOT NULL,
            patient_id TEXT NOT NULL, visit_id TEXT NOT NULL, fetus_number INTEGER NOT NULL,
            state TEXT NOT NULL, reviewer TEXT NOT NULL, findings TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def record(media_id):
    # Import lazily to use the active application database and storage paths.
    from main import get_db, UPLOADS_DIR
    conn = get_db()
    row = conn.execute('''SELECT m.*, v.scan_type, v.visit_type, v.patient_id AS visit_patient
        FROM media_records m JOIN visits v ON CAST(v.id AS TEXT)=m.visit_id
        WHERE m.id=?''', (media_id,)).fetchone()
    if not row or str(row['patient_id']) != str(row['visit_patient']) or (row['scan_type'] or row['visit_type'] or '').lower() != 'fetal echo':
        conn.close()
        raise HTTPException(404, 'Fetal Echo image not found for this visit')
    item = dict(row)
    url = item.get('url') or ''
    if not url.startswith('/uploads/') or os.path.basename(url) != url[len('/uploads/'):]:
        conn.close()
        raise HTTPException(400, 'Image storage reference is invalid')
    return conn, item, os.path.join(UPLOADS_DIR, os.path.basename(url))


def response(conn, item):
    row = conn.execute('SELECT * FROM fetal_ai_analysis WHERE media_id=?', (item['id'],)).fetchone()
    data = dict(row) if row else {}
    montage = json.loads(data['montage_json']) if data.get('montage_json') else {}
    return {'montage': montage, 'patient_id': item['patient_id'], 'visit_id': item['visit_id'], 'image_id': item['id'], 'original_image': item['url'], 'processed_image': None,
            'classification': {'manual_view': data.get('manual_view', ''), 'model_status': 'Model Unavailable', 'verified': False},
            'image_quality': json.loads(data['quality_json']) if data.get('quality_json') else None,
            'metadata': json.loads(data['metadata_json']) if data.get('metadata_json') else None,
            'segmentation': {'status': 'Model Unavailable'}, 'measurements': [], 'findings': [], 'graphs': [],
            'missing_information': ['Validated models', 'Verified calibration', 'Approved references', 'Clinical review'],
            'analysis_status': 'Clinical Review Required' if row else 'Analysis Pending', 'model_version': None, 'clinical_verification': 'Not verified'}

@router.get('/images/{media_id}')
def get_analysis(media_id: int):
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        return {'success': True, 'data': response(conn, item)}
    finally:
        conn.close()

@router.post('/images/{media_id}/analyse')
def analyse(media_id: int, single_four_chamber: bool = False):
    conn, item, path = record(media_id)
    try:
        init_tables(conn)
        try:
            cine = None
            if path.lower().endswith('.dcm'):
                from .cine import cine_metadata
                try:
                    cine = cine_metadata(path)
                except ValueError:
                    pass  # Single-frame DICOM follows the static imaging pipeline.
            if cine is not None:
                if single_four_chamber:
                    raise HTTPException(422, 'Choose a single still frame for FOCUS segmentation')
                metadata = {'format': 'DICOM cine', 'cine': cine}
                stats = None
                montage = {'version': 3, 'regions': [], 'model_status': 'Use the DICOM cine viewer to select and track frames'}
            else:
                pixels, metadata = load_image(path)
                stats = quality_stats(pixels)
                from .montage import analyse_montage
                montage = analyse_montage(pixels)
                stored = conn.execute('SELECT manual_view FROM fetal_ai_analysis WHERE media_id=?', (media_id,)).fetchone()
                if single_four_chamber:
                    if not stored or stored['manual_view'] != 'Four-chamber view':
                        raise HTTPException(422, 'Confirm that this is a single four-chamber frame first')
                    from .inference import focus_segmentation
                    montage['focus'] = focus_segmentation(pixels)
        except (ValueError, OSError, ImportError) as exc:
            raise HTTPException(422, 'Image could not be processed: ' + str(exc)) from exc
        conn.execute('''INSERT INTO fetal_ai_analysis (media_id, quality_json, metadata_json, montage_json) VALUES (?, ?, ?, ?)
            ON CONFLICT(media_id) DO UPDATE SET quality_json=excluded.quality_json, metadata_json=excluded.metadata_json, montage_json=excluded.montage_json, updated_at=CURRENT_TIMESTAMP''',
            (media_id, json.dumps(stats), json.dumps(metadata), json.dumps(montage)))
        conn.commit()
        from .longitudinal import database
        store = database(required=False)
        if store is not None:
            from pymongo.errors import PyMongoError
            try:
                store.media.update_one(
                    {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])},
                    {'$set': {'analysis': {'montage': montage, 'metadata': metadata, 'quality': stats}}},
                    upsert=True,
                )
            except PyMongoError as exc:
                raise HTTPException(503, 'Analysis saved locally, but MongoDB storage failed') from exc

        return {'success': True, 'data': response(conn, item)}
    finally:
        conn.close()

@router.put('/images/{media_id}/classification')
def classify(media_id: int, body: Classification):
    if body.view and body.view not in VIEWS:
        raise HTTPException(422, 'Unsupported anatomical view')
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        conn.execute('''INSERT INTO fetal_ai_analysis (media_id, manual_view) VALUES (?, ?)
            ON CONFLICT(media_id) DO UPDATE SET manual_view=excluded.manual_view, updated_at=CURRENT_TIMESTAMP''', (media_id, body.view))
        conn.commit()
        return {'success': True, 'data': response(conn, item)}
    finally:
        conn.close()


class LandmarkDistance(BaseModel):
    start: tuple[int, int]
    end: tuple[int, int]
    reference: tuple[int, int] | None = None
    label: str = Field(default='Landmark distance', min_length=1, max_length=100)


@router.post('/images/{media_id}/landmark-distance')
def measure_landmarks(media_id: int, landmarks: LandmarkDistance):
    from .measurements import cardiac_axis_degrees, distance_mm

    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()

    points = (landmarks.start, landmarks.end)
    if landmarks.reference is not None:
        points += (landmarks.reference,)
    if len(set(points)) != len(points):
        raise HTTPException(422, 'Select distinct landmarks')
    regions = (analysis['metadata'] or {}).get('spatial_regions', [])
    matching = []
    for region in regions:
        left, top, right, bottom = region['bounds']
        if all(left <= x <= right and top <= y <= bottom for x, y in points):
            matching.append(region)
    if len(matching) != 1:
        raise HTTPException(422, 'Both landmarks must lie in one unambiguous calibrated ultrasound region')
    region = matching[0]
    spacing = region['mm_per_pixel_xy']
    if landmarks.reference is None:
        value = distance_mm(*points, spacing)
        unit = 'mm'
    else:
        origin, direction, reference = points
        vectors = [((end[0] - origin[0]) * spacing[0], (origin[1] - end[1]) * spacing[1])
                   for end in (direction, reference)]
        value = abs(cardiac_axis_degrees(*vectors))
        unit = 'degrees'
    return {'success': True, 'data': {
        'image_id': media_id, 'label': landmarks.label, 'value': value, 'unit': unit,
        'source': 'Manual landmarks in original DICOM pixel coordinates',
        'points': points, 'calibration': region, 'verified': False,
    }}


class ReviewSubmission(BaseModel):
    scan_id: int = Field(gt=0)
    fetus_number: int = Field(ge=1, le=20)
    state: Literal['draft', 'approved']
    findings: str = Field(min_length=1, max_length=8000)


def reviewer_identity(authorization: str | None):
    # Provision credentials outside the demo login and generic users API.
    import hashlib
    import hmac

    token = authorization.removeprefix('Bearer ') if authorization and authorization.startswith('Bearer ') else ''
    digest = hashlib.sha256(token.encode()).hexdigest()
    reviewers = json.loads(os.environ.get('ECHO_FETAL_REVIEWERS', '{}'))
    for reviewer, expected in reviewers.items():
        if token and hmac.compare_digest(digest, expected):
            return reviewer
    raise HTTPException(401, 'A provisioned cardiologist review credential is required')


@router.post('/images/{media_id}/reviews')
def save_review(media_id: int, body: ReviewSubmission, authorization: str | None = Header(None)):
    reviewer = reviewer_identity(authorization)
    findings = body.findings.strip()
    if not findings:
        raise HTTPException(422, 'Enter reviewed findings')
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        conn.execute('BEGIN IMMEDIATE')
        scan = conn.execute(
            """SELECT findings FROM scans WHERE id=? AND patient_id=? AND visit_id=?
               AND lower(scan_type)='fetal echo'""",
            (body.scan_id, item['patient_id'], item['visit_id']),
        ).fetchone()
        if not scan:
            raise HTTPException(422, 'Select a fetal echo report for the same patient and visit')
        source = json.loads(scan['findings'] or '{}')
        report = source.get('fetal_echo_report', source) if isinstance(source, dict) else {}
        try:
            fetus_count = int(report.get('no_of_fetuses') or 0)
        except (AttributeError, TypeError, ValueError):
            fetus_count = 0
        if body.fetus_number > fetus_count:
            raise HTTPException(422, 'Save the fetus count in the target report before assigning findings')
        previous = conn.execute(
            'SELECT scan_id, fetus_number FROM fetal_ai_reviews WHERE media_id=? ORDER BY id DESC LIMIT 1',
            (media_id,),
        ).fetchone()
        if previous and (previous['scan_id'], previous['fetus_number']) != (body.scan_id, body.fetus_number):
            raise HTTPException(409, 'This image already has a review for a different report or fetus')
        cursor = conn.execute(
            """INSERT INTO fetal_ai_reviews (media_id, scan_id, patient_id, visit_id, fetus_number, state, reviewer, findings)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (media_id, body.scan_id, item['patient_id'], item['visit_id'], body.fetus_number, body.state, reviewer, findings),
        )
        audit_id = cursor.lastrowid
        conn.commit()
        return {'success': True, 'data': {'audit_id': audit_id, 'state': body.state}}
    finally:
        conn.close()


@router.get('/images/{media_id}/reviews')
def review_history(media_id: int, authorization: str | None = Header(None)):
    reviewer_identity(authorization)
    conn, _, _ = record(media_id)
    try:
        init_tables(conn)
        rows = conn.execute('SELECT * FROM fetal_ai_reviews WHERE media_id=? ORDER BY id DESC', (media_id,))
        return {'success': True, 'data': [dict(row) for row in rows]}
    finally:
        conn.close()


def approved_findings(conn, scan):
    init_tables(conn)
    rows = conn.execute(
        """SELECT r.id, r.media_id, r.fetus_number, r.findings, r.reviewer, r.created_at
           FROM fetal_ai_reviews r JOIN media_records m ON m.id=r.media_id
           WHERE r.scan_id=? AND r.patient_id=? AND r.visit_id=?
               AND m.patient_id=r.patient_id AND m.visit_id=r.visit_id AND r.state='approved'
               AND r.id=(SELECT MAX(latest.id) FROM fetal_ai_reviews latest WHERE latest.media_id=r.media_id)
           ORDER BY r.fetus_number, r.id""",
        (scan['id'], scan['patient_id'], scan['visit_id']),
    )
    return [dict(row) for row in rows]


class CardiacContours(BaseModel):
    heart: list[tuple[int, int]] = Field(min_length=3, max_length=300)
    thorax: list[tuple[int, int]] = Field(min_length=3, max_length=300)


@router.post('/images/{media_id}/contours')
def measure_contours(media_id: int, body: CardiacContours, authorization: str | None = Header(None)):
    from .measurements import contour_measurement

    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        metadata = response(conn, item)['metadata'] or {}
        try:
            data = contour_measurement(body.heart, body.thorax, metadata.get('spatial_regions', []))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if authorization:
            from datetime import datetime, timezone
            from pymongo.errors import PyMongoError
            from .longitudinal import database

            reviewer = reviewer_identity(authorization)
            document = {'heart': body.heart, 'thorax': body.thorax, 'result': data,
                        'timestamp': datetime.now(timezone.utc), 'reviewer': reviewer}
            try:
                collection = database().media
                scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
                assigned = collection.find_one(scope, {'identity': 1})
                if not assigned or not assigned.get('identity'):
                    raise HTTPException(409, 'Assign a fetus before saving measurements')
                identity = assigned['identity']
                document.update(pregnancy=identity['pregnancy'], fetus=identity['fetus'])
                updated = collection.update_one(
                    {**scope, 'identity': identity},
                    {'$push': {'contour_history': document}, '$set': {'contours': document}},
                )
            except PyMongoError as exc:
                raise HTTPException(503, 'Could not save contour measurement') from exc
            if not updated.matched_count:
                raise HTTPException(409, 'Assign a fetus before saving measurements')
        return {'success': True, 'data': data}
    finally:
        conn.close()


class ReferenceRequest(BaseModel):
    reference_id: str = Field(min_length=1, max_length=120)
    value: float = Field(allow_inf_nan=False)
    units: str = Field(min_length=1, max_length=30)
    biometrics: dict[str, float] = Field(default_factory=dict)


@router.post('/scans/{scan_id}/z-score')
def calculate_z_score(scan_id: int, body: ReferenceRequest):
    from .references import evaluate_reference
    from main import get_db

    configuration = os.getenv('ECHO_FETAL_REFERENCE_CONFIG')
    if not configuration:
        raise HTTPException(503, 'No clinician-approved reference equations are configured')
    with open(configuration, encoding='utf-8') as file:
        spec = json.load(file).get(body.reference_id)
    if not spec:
        raise HTTPException(404, 'Reference equation is unavailable')
    conn = get_db()
    try:
        scan = conn.execute("SELECT findings FROM scans WHERE id=? AND lower(scan_type)='fetal echo'", (scan_id,)).fetchone()
    finally:
        conn.close()
    if not scan:
        raise HTTPException(404, 'Fetal Echo examination not found')
    report = json.loads(scan['findings'] or '{}')
    report = report.get('fetal_echo_report', report)
    try:
        weeks = int(report['ga_weeks'])
        days = int(report['ga_days'])
        if weeks < 0 or not 0 <= days <= 6:
            raise ValueError('Invalid examination gestational age')
        data = evaluate_reference(spec, value=body.value, units=body.units,
                                  gestational_days=7 * weeks + days, biometrics=body.biometrics)
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        raise HTTPException(422, 'Examination data or reference parameters are invalid or out of range') from exc
    return {'success': True, 'data': data}


@router.get('/images/{media_id}/cine')
def get_cine_metadata(media_id: int):
    from .cine import cine_metadata

    conn, _, path = record(media_id)
    conn.close()
    if not path.lower().endswith('.dcm'):
        raise HTTPException(422, 'DICOM cine metadata requires a DICOM file')
    try:
        return {'success': True, 'data': cine_metadata(path)}
    except (ValueError, OSError, AttributeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get('/images/{media_id}/cine/frames/{index}')
def get_cine_frame(media_id: int, index: int):
    from fastapi.responses import Response
    from .cine import extract_dicom_frame, cine_metadata

    conn, _, path = record(media_id)
    conn.close()
    if not path.lower().endswith('.dcm'):
        raise HTTPException(422, 'Frame extraction requires a DICOM cine')
    try:
        cine_metadata(path)
        return Response(extract_dicom_frame(path, index), media_type='image/png')
    except (ValueError, OSError, AttributeError, RuntimeError, NotImplementedError) as exc:
        raise HTTPException(422, 'Could not decode this DICOM cine frame') from exc


class FetusIdentity(BaseModel):
    pregnancy: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    fetus: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    reason: str = Field(min_length=1, max_length=300)


@router.put('/images/{media_id}/fetus')
def assign_fetus(media_id: int, body: FetusIdentity, authorization: str | None = Header(None)):
    from datetime import datetime, timezone
    from pymongo.errors import PyMongoError
    from .longitudinal import database

    reviewer = reviewer_identity(authorization)
    conn, item, _ = record(media_id)
    conn.close()
    if not body.reason.strip():
        raise HTTPException(422, 'Enter a reason for the assignment')
    event = {**body.model_dump(), 'reviewer': reviewer, 'timestamp': datetime.now(timezone.utc)}
    scope = {'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
    try:
        database().media.update_one({'_id': media_id, **scope},
                                    {'$set': {**scope, 'identity': event}, '$push': {'assignments': event}},
                                    upsert=True)
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not save fetus assignment') from exc
    return {'success': True, 'data': {'media_id': media_id, **event}}


@router.get('/images/{media_id}/fetus/history')
def fetus_history(media_id: int, authorization: str | None = Header(None)):
    from pymongo.errors import PyMongoError
    from .longitudinal import database

    reviewer_identity(authorization)
    conn, item, _ = record(media_id)
    conn.close()
    patient = str(item['patient_id'])
    try:
        collection = database().media
        document = collection.find_one({'_id': media_id, 'patient_id': patient, 'visit_id': str(item['visit_id'])},
                                       {'identity': 1, 'assignments': 1})
        if not document or 'identity' not in document:
            return {'success': True, 'data': {'identity': None, 'assignments': [], 'measurements': []}}
        identity = document['identity']
        history = list(collection.find({'patient_id': patient, 'identity.pregnancy': identity['pregnancy'],
                                        'identity.fetus': identity['fetus'], 'contours.pregnancy': identity['pregnancy'],
                                        'contours.fetus': identity['fetus']},
                                       {'visit_id': 1, 'contours': 1}).sort('contours.timestamp', 1))
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not load fetus history') from exc
    return {'success': True, 'data': {'identity': identity, 'assignments': document['assignments'], 'measurements': history}}


class CineTrackingRequest(BaseModel):
    frame: int = Field(ge=0)
    box: tuple[int, int, int, int]


@router.post('/images/{media_id}/cine/track')
def track_cine(media_id: int, body: CineTrackingRequest):
    import cv2
    import numpy as np
    from .cine import cine_metadata, extract_dicom_frame, track_template

    conn, _, path = record(media_id)
    conn.close()
    if not path.lower().endswith('.dcm'):
        raise HTTPException(422, 'This tracker requires a DICOM cine')
    try:
        metadata = cine_metadata(path)
        stop = min(metadata['frame_count'], body.frame + 60)
        if body.frame >= stop:
            raise ValueError('Start frame is outside the recording')
        frames = (cv2.imdecode(np.frombuffer(extract_dicom_frame(path, index), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                  for index in range(body.frame, stop))
        tracked = track_template(frames, body.box)
        times = metadata['timestamps_seconds']
        for index, row in enumerate(tracked, body.frame):
            row.update(frame=index, time_seconds=times[index] if times is not None else None)
        return {'success': True, 'data': {'track': tracked, 'verified': False,
                'complete': len(tracked) == stop - body.frame, 'source': 'Manual region and OpenCV template correlation'}}
    except (ValueError, OSError, AttributeError, RuntimeError, NotImplementedError) as exc:
        raise HTTPException(422, str(exc)) from exc


class SpectralTrace(BaseModel):
    points: list[tuple[int, int]] = Field(min_length=3, max_length=300)


@router.post('/images/{media_id}/spectral-trace')
def trace_doppler(media_id: int, body: SpectralTrace):
    from .doppler import waveform

    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        metadata = response(conn, item)['metadata'] or {}
        try:
            result = waveform(body.points, metadata.get('spectral_regions', []))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {'success': True, 'data': result}
    finally:
        conn.close()


@router.get('/reference-equations')
def list_reference_equations():
    configuration = os.getenv('ECHO_FETAL_REFERENCE_CONFIG')
    if not configuration:
        return {'success': True, 'data': []}
    with open(configuration, encoding='utf-8') as file:
        entries = json.load(file)
    return {'success': True, 'data': [
        {'id': key, **{field: spec.get(field) for field in ('source', 'version', 'population', 'units', 'input_ranges')}}
        for key, spec in entries.items() if spec.get('approved_by')
    ]}
