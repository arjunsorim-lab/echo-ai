"""Research analysis endpoints. They do not provide clinical authorization."""
import json
import os
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from typing import Literal
from .image_processing import load_image

router = APIRouter(prefix='/api/fetal-ai', tags=['fetal research'])
VIEWS = ['Three-vessel view', 'Four-chamber view', 'Five-chamber view', 'Left ventricular outflow tract (LVOT)', 'Right ventricular outflow tract (RVOT)', 'Systemic veins', 'Ductal arch', 'Aortic arch', 'Venae cavae']

from .montage import LABELS, LANDMARK_VIEWS, supported_landmarks

VIEWS = list(dict.fromkeys(VIEWS + [label for _, label in LABELS]))




def selected_frame_spacing(metadata, frame_bounds):
    """Return mm/pixel only when one DICOM region covers the full selected frame."""
    if not frame_bounds:
        return None
    x, y, width, height = frame_bounds
    regions = (metadata or {}).get('spatial_regions') or []
    matches = []
    for region in regions:
        bounds = region.get('bounds') or []
        if len(bounds) != 4:
            continue
        left, top, right, bottom = bounds
        if left <= x and top <= y and right >= x + width - 1 and bottom >= y + height - 1:
            matches.append(region)
    if len(matches) != 1:
        return None
    from .measurements import validated_spacing
    try:
        return validated_spacing(matches[0]).tolist()
    except ValueError:
        return None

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
    segmentation = montage.get('chamber_segmentation') or {}
    if segmentation:
        # Bind cached inference to its source image so the UI can reject stale masks.
        segmentation['image_id'] = item['id']
    if segmentation.get('label_map') and not segmentation.get('quality_control'):
        # Recheck older cached masks so a stale response cannot republish pixel
        # counts as valid measurements after the quality gate was introduced.
        try:
            import base64
            from io import BytesIO
            import numpy as np
            from PIL import Image
            from .chamber_segmentation import assess_prediction_quality
            labels = np.asarray(Image.open(BytesIO(base64.b64decode(segmentation['label_map'], validate=True))))
            segmentation['quality_control'] = assess_prediction_quality(labels)
            segmentation['measurement_status'] = (
                'Research candidate' if segmentation['quality_control']['measurements_eligible']
                else 'Measurement withheld'
            )
        except (ValueError, OSError, ImportError):
            segmentation['quality_control'] = {
                'measurements_eligible': False,
                'flags': ['Stored segmentation mask could not be validated.'],
            }
            segmentation['measurement_status'] = 'Measurement withheld'
    focus = montage.get('focus') or {}
    if focus.get('overlay'):
        from .inference import focus_cache_key
        active_key = focus_cache_key()
        if not active_key or focus.get('cache_key') != active_key:
            focus = montage['focus'] = {'status': 'Outdated inference', 'region_id': focus.get('region_id')}
    if focus.get('flags') or focus.get('status') == 'Measurement withheld' or focus.get('mask_relationship') not in (None, 'contained', 'within research tolerance'):
        focus['cardiothoracic_area_ratio'] = None
        focus['research_candidate_ratio'] = None
    # Only expose values with an identified source. FOCUS masks remain research
    # candidates and are deliberately excluded from scientific measurements.
    measurements = list(montage.get('measurements') or [])
    # Graph observations are built in the frontend from approved, calibrated
    # records. OCR text remains source metadata and must not be emitted as a graph.
    graphs = []
    return {'montage': montage, 'patient_id': item['patient_id'], 'visit_id': item['visit_id'], 'image_id': item['id'], 'original_image': item['url'], 'processed_image': None,
            'classification': {'manual_view': data.get('manual_view', ''), 'model_status': montage.get(
    'model_status', 'Not evaluated'
), 'verified': False},
            'image_quality': json.loads(data['quality_json']) if data.get('quality_json') else None,
            'metadata': json.loads(data['metadata_json']) if data.get('metadata_json') else None,
            'segmentation': {
    'status': montage.get('focus', {}).get(
        'status', 'Not evaluated'
    )
}, 'measurements': measurements, 'findings': [
    {
        'region_id': region['id'],
        'view': region.get('view'),
        'source': region.get('method'),
        'verified': False
    }
    for region in montage.get('regions', [])
    if region.get('view')
], 'graphs': graphs,
            'landmark_views': {name: sorted(views) for name, views in LANDMARK_VIEWS.items()},
            'landmark_model_configured': bool(os.getenv('ECHO_FETAL_LANDMARK_MANIFEST')),
            'missing_information': ['Validated models', 'Verified calibration', 'Approved references', 'Clinical review'],
            'analysis_status': 'Clinical Review Required' if row else 'Analysis Pending', 'model_version': None, 'clinical_verification': 'Not verified'}

@router.get('/images/{media_id}')
def get_analysis(media_id: int):
    conn, item, image_path = record(media_id)
    try:
        init_tables(conn)
        data = response(conn, item)
        segmentation = data['montage'].get('chamber_segmentation') or {}
        if segmentation.get('mask_id'):
            from .longitudinal import database
            from pymongo.errors import PyMongoError

            try:
                store = database(required=False)
                scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
                doc = (store.media.find_one(scope, {'identity': 1, 'chamber_class_reviews': 1}) or {}) if store is not None else {}
                identity = doc.get('identity') or {}
                review = next((event for event in reversed(doc.get('chamber_class_reviews', []))
                               if event.get('mask_id') == segmentation['mask_id']
                               and event.get('region_id') == segmentation.get('region_id')
                               and event.get('fetus') == identity.get('fetus')
                               and event.get('pregnancy') == identity.get('pregnancy')), None)
                if review:
                    segmentation['review_action'] = review['action']
                    segmentation['review_details'] = {
                        'reviewer': review.get('reviewer'),
                        'timestamp': review.get('timestamp'),
                        'reason': review.get('reason'),
                    }
                    if review.get('action') == 'reject':
                        segmentation['area_ratios'] = None
                        segmentation['calibrated_areas_mm2'] = None
                        segmentation['pair_overlays'] = {}
                        segmentation['anatomical_pixel_counts'] = {}
                        segmentation['anatomical_masks'] = {}
                        segmentation['measurement_status'] = 'Mask rejected by reviewer'
                    if review.get('action') == 'identify' and review.get('classes'):
                        # Rebuild labels from the saved image-specific review after page refresh.
                        import base64
                        from io import BytesIO
                        import numpy as np
                        from PIL import Image

                        class_map = {str(index): name for name, index in review['classes'].items()}
                        labels = np.asarray(Image.open(BytesIO(base64.b64decode(review['label_map'], validate=True))))
                        segmentation['anatomical_channels'] = class_map
                        from .chamber_segmentation import same_frame_area_ratios, chamber_pair_overlay, assess_prediction_quality, assess_reviewed_prediction_quality
                        segmentation['quality_control'] = (assess_reviewed_prediction_quality(labels)
                            if segmentation.get('quality_control', {}).get('policy') == 'reviewed-five-class-unet-v1'
                            else assess_prediction_quality(labels, review['classes']['Background']))
                        segmentation['background_channel'] = review['classes']['Background']
                        segmentation['measurement_status'] = ('Research candidate'
                            if segmentation['quality_control']['measurements_eligible'] else 'Measurement withheld')
                        segmentation['anatomical_pixel_counts'] = {
                            name: int(np.count_nonzero(labels == int(index)))
                            for index, name in class_map.items() if name != 'Background'
                        }
                        segmentation['area_ratios'] = same_frame_area_ratios(
                            segmentation['anatomical_pixel_counts'],
                            segmentation.get('quality_control') or {},
                        )
                        segmentation['calibrated_areas_mm2'] = None
                        if segmentation['quality_control']['measurements_eligible'] and segmentation.get('bounds'):
                            bounds = segmentation['bounds']
                            regions = (data.get('metadata') or {}).get('spatial_regions') or []
                            matched = [region for region in regions if region['bounds'][0] <= bounds[0]
                                and region['bounds'][1] <= bounds[1]
                                and region['bounds'][2] >= bounds[0] + bounds[2] - 1
                                and region['bounds'][3] >= bounds[1] + bounds[3] - 1]
                            segmentation['calibrated_areas_mm2'] = None
                            if len(matched) == 1:
                                try:
                                    from .measurements import validated_spacing
                                    sx, sy = validated_spacing(matched[0])
                                    segmentation['calibrated_areas_mm2'] = {name: count * sx * sy
                                        for name, count in segmentation['anatomical_pixel_counts'].items()}
                                except ValueError:
                                    pass
                        if segmentation['quality_control']['measurements_eligible']:
                            source_pixels, _meta = load_image(image_path)
                            x, y, width, height = segmentation.get('bounds') or [0, 0, labels.shape[1], labels.shape[0]]
                            selected_pixels = source_pixels[y:y+height, x:x+width]
                            segmentation['pair_overlays'] = {pair: chamber_pair_overlay(selected_pixels, labels, class_map, pair)
                                for pair in ('ventricular-area', 'atrial-area')}
                            segmentation['bounds'] = [x, y, width, height]
                        else:
                            segmentation['area_ratios'] = None
                            segmentation['pair_overlays'] = {}
                        segmentation['mapping_source'] = 'Image-specific authenticated reviewer correction'
            except PyMongoError:
                segmentation['review_status_unavailable'] = True
            except (KeyError, TypeError, ValueError, OSError):
                segmentation['review_status_unavailable'] = True
                segmentation['area_ratios'] = None
                segmentation['calibrated_areas_mm2'] = None
                segmentation['pair_overlays'] = {}
                quality = segmentation.setdefault('quality_control', {})
                quality['measurements_eligible'] = False
                quality['flags'] = list(dict.fromkeys([*(quality.get('flags') or []),
                    'Reviewed mask could not be aligned to its source panel.']))
                segmentation['measurement_status'] = 'Measurement withheld: reviewed mask could not be aligned to its source panel'
        return {'success': True, 'data': data}
    finally:
        conn.close()


@router.get('/images/{media_id}/scientific-dataset')
def scientific_dataset(media_id: int, format: Literal['json', 'csv'] = 'json'):
    """Export source observations and current saved measurement records with provenance."""
    from fastapi.responses import Response
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()
    rows = []
    columns = ['measurement_id', 'name', 'value', 'unit', 'image_id', 'patient_id', 'visit_id', 'fetus_id',
               'anatomical_view', 'frame_id', 'cardiac_phase', 'method', 'source', 'calibration',
               'calibration_status', 'reference_protocol', 'verification_status', 'verified', 'research_candidate',
               'reviewer', 'reviewed_at', 'supersedes', 'correction_reason', 'panel_id', 'anatomical_structure', 'annotation_coordinates']

    def dataset_row(measurement, *, measurement_id=None, state=None, reviewer=None,
                    reviewed_at=None, supersedes=None, correction_reason=None, fetus_id=None):
        calibration = measurement.get('calibration')
        verified = state == 'approved' or (state is None and bool(measurement.get('verified', False)))
        if hasattr(reviewed_at, 'isoformat'):
            reviewed_at = reviewed_at.isoformat()
        rows.append({
            'measurement_id': measurement_id,
            'name': measurement.get('name') or measurement.get('label'),
            'value': measurement.get('value'), 'unit': measurement.get('unit'),
            'image_id': media_id, 'patient_id': item['patient_id'], 'visit_id': item['visit_id'],
            'fetus_id': fetus_id, 'panel_id': measurement.get('region_id'),
            'anatomical_structure': measurement.get('structure'),
            'annotation_coordinates': measurement.get('points') or measurement.get('contours') or (
                {'mask_class': measurement['mask_class'], 'label_map': measurement['label_map']}
                if 'mask_class' in measurement and 'label_map' in measurement else None),
            'anatomical_view': measurement.get('anatomical_view'), 'frame_id': measurement.get('frame_id'),
            'cardiac_phase': measurement.get('cardiac_phase'), 'method': measurement.get('method'),
            'source': measurement.get('source'), 'calibration': calibration,
            'calibration_status': 'calibrated' if calibration else 'not supplied',
            'reference_protocol': measurement.get('reference_protocol'),
            'verification_status': state or ('approved' if verified else 'unverified'),
            'verified': verified, 'research_candidate': measurement.get('research_candidate') is True, 'reviewer': reviewer,
            'reviewed_at': reviewed_at, 'supersedes': supersedes,
            'correction_reason': correction_reason,
        })

    # OCR values are retained as source-reported observations, never upgraded to
    # app-measured or clinically approved data.
    for measurement in analysis.get('measurements', []):
        dataset_row(measurement, state='source-reported' if not measurement.get('verified') else 'approved')

    # Add current saved records from the existing fetus-scoped review store.
    # Old revisions are excluded from the exported measurement dataset; their
    # correction link and reason remain on the current record.
    from .longitudinal import database
    from pymongo.errors import PyMongoError
    try:
        store = database(required=False)
        document = store.media.find_one(
            {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])},
            {'identity': 1, 'chamber_contour_history': 1, 'measurement_review_history': 1},
        ) if store is not None else None
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not load saved scientific measurements') from exc
    if document:
        identity = document.get('identity') or {}
        entries = [entry for entry in document.get('chamber_contour_history', [])
                   if identity and entry.get('pregnancy') == identity.get('pregnancy')
                   and entry.get('fetus') == identity.get('fetus')]
        superseded = {entry.get('supersedes') for entry in entries if entry.get('supersedes')}
        reviews = [entry for entry in document.get('measurement_review_history', [])
                   if identity and entry.get('pregnancy') == identity.get('pregnancy')
                   and entry.get('fetus') == identity.get('fetus')]
        latest_review = {}
        for review in reviews:
            latest_review[review.get('measurement_id')] = review
        for entry in entries:
            measurement_id = entry.get('measurement_id')
            if not measurement_id or measurement_id in superseded:
                continue
            review = latest_review.get(measurement_id)
            state = review.get('state') if review else 'awaiting review'
            dataset_row(entry.get('result') or {}, measurement_id=measurement_id,
                        state=state, reviewer=(review or {}).get('reviewer') or entry.get('reviewer'),
                        reviewed_at=(review or {}).get('timestamp'), supersedes=entry.get('supersedes'),
                        correction_reason=entry.get('reason'), fetus_id=entry.get('fetus'))
    try:
        import pandas as pd
        dataset = pd.DataFrame(rows, columns=columns)
    except ImportError:
        dataset = None
    if format == 'csv':
        # Protect spreadsheet applications from interpreting text as formulas.
        import csv
        from io import StringIO
        output = StringIO(newline='')
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "'" + value if isinstance(value, str) and value.startswith(('=', '+', '-', '@', '\t', '\r')) else value for key, value in row.items()})
        return Response(output.getvalue(), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename="fetal-measurements-{media_id}.csv"'})
    return {'success': True, 'data': json.loads(dataset.to_json(orient='records')) if dataset is not None else rows}

@router.post('/images/{media_id}/analyse')
def analyse(media_id: int, single_four_chamber: bool = False, region_id: int | None = None):
    conn, item, path = record(media_id)
    try:
        init_tables(conn)
        if region_id is not None and not single_four_chamber:
            raise HTTPException(422, 'Confirm a single four-chamber region before segmentation')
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
                montage = {'version': 6, 'regions': [], 'model_status': 'Use the DICOM cine viewer to select and track frames'}
            else:
                pixels, metadata = load_image(path)
                stats = None
                from .montage import analyse_montage
                montage = analyse_montage(pixels)
                explicit_panel = single_four_chamber and region_id is not None
                stored = conn.execute('SELECT manual_view, montage_json FROM fetal_ai_analysis WHERE media_id=?',
                                      (media_id,)).fetchone()
                previous = json.loads(stored['montage_json']) if stored and stored['montage_json'] else {}
                confirmation = previous.get('confirmed_four_chamber')
                restored = next((panel for panel in montage['regions']
                                 if confirmation and panel['id'] == confirmation['region_id']
                                 and panel['bounds'] == confirmation['bounds']), None)
                if not single_four_chamber:
                    candidates = [panel for panel in montage['regions'] if panel.get('view') == 'Four-chamber view']
                    chosen = restored or (candidates[0] if len(candidates) == 1 else None)
                    if chosen is not None:
                        single_four_chamber = True
                        region_id = chosen['id']
                if restored is not None:
                    montage['confirmed_four_chamber'] = confirmation
                if single_four_chamber:
                    if region_id is not None:
                        selected_region = next((region for region in montage['regions'] if region['id'] == region_id), None)
                        if selected_region is None:
                            raise HTTPException(422, 'Selected montage region was not found')
                        left, top, width, height = selected_region['bounds']
                        frame = pixels[top:top + height, left:left + width]
                        if frame.size == 0:
                            raise HTTPException(422, 'Selected region has no image pixels')
                        if explicit_panel:
                            montage['confirmed_four_chamber'] = {
                                'region_id': region_id, 'bounds': selected_region['bounds'],
                                'source': 'manual confirmation',
                            }
                    else:
                        if not stored or stored['manual_view'] != 'Four-chamber view':
                            raise HTTPException(422, 'Confirm that this is a single four-chamber frame first')
                        if len(montage['regions']) > 1:
                            raise HTTPException(422, 'Choose one montage region to segment as a four-chamber frame')
                        frame = pixels
                    frame_bounds = [left, top, width, height] if region_id is not None else [0, 0, pixels.shape[1], pixels.shape[0]]
                    spacing_xy = selected_frame_spacing(metadata, frame_bounds)
                    from .inference import focus_segmentation
                    bundle = os.getenv('ECHO_FETAL_FOCUS_COMPARISON_DIR')
                    focus = montage['focus'] = focus_segmentation(frame)
                    if bundle:
                        try:
                            from .focus_comparison import focus_reference
                            focus['reference'] = focus_reference(bundle)
                        except (ImportError, OSError, ValueError, KeyError):
                            pass
                    if spacing_xy is not None and focus.get('cardiothoracic_area_ratio') is not None:
                        sx, sy = spacing_xy
                        focus['calibrated_areas'] = {
                            'cardiac_area_mm2': focus['cardiac_area_pixels'] * sx * sy,
                            'thoracic_area_mm2': focus['thoracic_area_pixels'] * sx * sy,
                        }
                    montage['focus']['region_id'] = region_id
                    trained_manifest = os.environ.get('ECHO_FETAL_CHAMBER_MODEL_MANIFEST')
                    checkpoint = os.environ.get('ECHO_FETAL_CHAMBER_CHECKPOINT')
                    if trained_manifest:
                        try:
                            from .chamber_segmentation import segment_reviewed_chambers
                            result = segment_reviewed_chambers(frame, trained_manifest, spacing_xy)
                            labels = result.pop('labels')
                            result['overlay'] = result['diagnostics']['overlay']
                            import base64
                            from io import BytesIO
                            from PIL import Image
                            mask_file = BytesIO()
                            Image.fromarray(labels).save(mask_file, format='PNG')
                            result['label_map'] = base64.b64encode(mask_file.getvalue()).decode('ascii')
                            from hashlib import sha256
                            result['region_id'] = region_id
                            result['image_id'] = media_id
                            result['bounds'] = [left, top, width, height] if region_id is not None else [0, 0, frame.shape[1], frame.shape[0]]
                            identity_payload = [region_id, result['bounds'], result['version'], result['label_map']]
                            result['mask_id'] = sha256(json.dumps(identity_payload).encode()).hexdigest()
                            from .chamber_segmentation import chamber_pair_overlay
                            if result.get('quality_control', {}).get('measurements_eligible'):
                                result['pair_overlays'] = {
                                    pair: chamber_pair_overlay(frame, labels, result['anatomical_channels'], pair)
                                    for pair in ('ventricular-area', 'atrial-area')
                                }
                            else:
                                result['pair_overlays'] = {}
                            montage['chamber_segmentation'] = result
                        except (OSError, ValueError, ImportError, RuntimeError, KeyError) as exc:
                            montage['chamber_segmentation'] = {'status': 'unavailable', 'reason': str(exc), 'verified': False}
                    elif checkpoint:
                        try:
                            from .chamber_segmentation import segment_unlabelled, research_overlay, chamber_pair_overlay
                            result = segment_unlabelled(frame, checkpoint, spacing_xy)
                            labels = result.pop('labels')
                            result['overlay'] = research_overlay(frame, labels)
                            import base64
                            from io import BytesIO
                            from PIL import Image
                            mask_file = BytesIO()
                            Image.fromarray(labels).save(mask_file, format='PNG')
                            result['label_map'] = base64.b64encode(mask_file.getvalue()).decode('ascii')
                            from hashlib import sha256
                            result['version'] = 'DPC-MSGATNet author checkpoint · research only'
                            result['region_id'] = region_id
                            result['image_id'] = media_id
                            result['bounds'] = [left, top, width, height] if region_id is not None else [0, 0, frame.shape[1], frame.shape[0]]
                            identity_payload = [region_id, result['bounds'], result['version'], result['label_map']]
                            result['mask_id'] = sha256(json.dumps(identity_payload).encode()).hexdigest()
                            result['verified'] = False
                            result['pair_overlays'] = {}
                            if result.get('mapping_verified') and result['quality_control']['measurements_eligible']:
                                result['pair_overlays'] = {
                                    pair: chamber_pair_overlay(frame, labels, result['anatomical_channels'], pair)
                                    for pair in ('ventricular-area', 'atrial-area')
                                }
                            montage['chamber_segmentation'] = result
                        except (OSError, ValueError, ImportError, RuntimeError) as exc:
                            montage['chamber_segmentation'] = {'status': 'unavailable', 'reason': str(exc), 'verified': False}
                    else:
                        montage['chamber_segmentation'] = {'status': 'unavailable', 'reason': 'No chamber checkpoint is configured', 'verified': False}
                    if region_id is not None:
                        montage['focus']['source_bounds'] = [left, top, left + width, top + height]
                        if montage['focus'].get('overlay') and not montage['focus'].get('reference'):
                            import base64
                            import numpy as np
                            from io import BytesIO
                            from PIL import Image
                            from .image_processing import normalise

                            background = np.repeat((normalise(pixels) * 255).astype(np.uint8)[..., None], 3, axis=2)
                            full_image = Image.fromarray(background)
                            encoded = montage['focus']['overlay'].split(',', 1)[1]
                            layer = Image.open(BytesIO(base64.b64decode(encoded))).convert('RGB')
                            full_image.paste(layer, (left, top))
                            output = BytesIO()
                            full_image.save(output, format='PNG')
                            montage['focus']['overlay'] = 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()
                configured = os.getenv('ECHO_FETAL_LANDMARK_MANIFEST')
                if configured:
                    automatic = montage['landmark_predictions'] = []
                    unavailable = montage['landmark_unavailable'] = []
                    heatmap_cache = {}
                    for panel in montage['regions']:
                        view = panel.get('view')
                        if single_four_chamber and panel['id'] == region_id:
                            view = 'Four-chamber view'
                        for label in supported_landmarks(view):
                            request = LandmarkPrediction(label=label, anatomical_view=view, region_id=panel['id'])
                            try:
                                result = predict_panel_measurement(
                                    media_id, request, pixels, {'montage': montage, 'metadata': metadata}, configured, heatmap_cache)
                            except HTTPException as exc:
                                unavailable.append({'region_id': panel['id'], 'name': label, 'reason': exc.detail})
                                continue
                            if result['unit'] != 'pixels':
                                automatic.append(result)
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

class ChamberClassReview(BaseModel):
    classes: dict[str, int] = Field(default_factory=dict)
    action: Literal['identify', 'reject'] = 'identify'
    mask_id: str | None = None
    reason: str = Field(min_length=1, max_length=1000)


@router.post('/images/{media_id}/chamber-classes/review')
def review_chamber_classes(media_id: int, body: ChamberClassReview, authorization: str | None = Header(None)):
    """Record a reviewer interpretation of this image's numbered masks, without approval."""
    import base64
    from datetime import datetime, timezone
    from io import BytesIO
    from uuid import uuid4
    import numpy as np
    from PIL import Image
    from pymongo.errors import PyMongoError
    from .longitudinal import database

    reviewer = reviewer_identity(authorization)
    names = {'Left ventricle', 'Right ventricle', 'Left atrium', 'Right atrium', 'Background'}
    if not body.reason.strip() or (body.action == 'identify' and (set(body.classes) != names or set(body.classes.values()) != set(range(5)))):
        raise HTTPException(422, 'Assign every numbered class once, including background, and provide a reason')
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
        segmentation = (analysis.get('montage') or {}).get('chamber_segmentation') or {}
    finally:
        conn.close()
    if not segmentation.get('label_map'):
        raise HTTPException(422, 'Run chamber segmentation for this image first')
    if segmentation.get('mask_id') and body.mask_id != segmentation['mask_id']:
        raise HTTPException(409, 'The mask changed. Reload the analysis before reviewing it.')
    if body.action == 'identify' and segmentation.get('mapping_locked'):
        fixed_map = {name: int(index) for index, name in segmentation.get('anatomical_channels', {}).items()}
        if body.classes != fixed_map:
            raise HTTPException(422, 'This evaluated model has a fixed verified class mapping; reject the mask if its anatomy is incorrect.')
    quality = segmentation.get('quality_control') or {}
    proposed_background = segmentation.get('background_channel', 4)
    background = body.classes.get('Background', proposed_background)
    if (body.action == 'identify' and quality.get('measurements_eligible') is False
            and (segmentation.get('mapping_locked') or background == proposed_background)):
        reasons = ' '.join(quality.get('flags') or ['The model mask did not pass technical quality checks.'])
        raise HTTPException(422, 'This mask cannot be assigned to measurements: ' + reasons)
    try:
        labels = np.asarray(Image.open(BytesIO(base64.b64decode(segmentation['label_map'], validate=True))))
        if labels.ndim != 2 or not set(np.unique(labels)).issubset(set(range(5))):
            raise ValueError('Invalid segmentation label map')
        from .chamber_segmentation import assess_prediction_quality, assess_reviewed_prediction_quality
        # The dominance and boundary checks apply to the foreground classes.
        mask_quality = (assess_reviewed_prediction_quality(labels)
                        if quality.get('policy') == 'reviewed-five-class-unet-v1'
                        else assess_prediction_quality(labels, background))
        if body.action == 'identify' and not mask_quality['measurements_eligible']:
            raise ValueError('This mask cannot be assigned to measurements: ' + ' '.join(mask_quality['flags']))
        counts = {name: int(np.count_nonzero(labels == index)) for name, index in body.classes.items()}
        if body.action == 'identify' and any(counts[name] == 0 for name in names - {'Background'}):
            raise ValueError('Each selected chamber class must contain pixels')
        source_conn, _source_item, source_path = record(media_id)
        source_conn.close()
        source_pixels, _meta = load_image(source_path)
        x, y, width, height = segmentation.get('bounds') or [0, 0, source_pixels.shape[1], source_pixels.shape[0]]
        source_pixels = source_pixels[y:y+height, x:x+width]
        if source_pixels.shape[:2] != labels.shape:
            raise ValueError('Saved mask coordinates do not match its source image region')
        from .chamber_segmentation import chamber_pair_overlay, same_frame_area_ratios
        pair_overlays = ({pair: chamber_pair_overlay(source_pixels, labels,
            {str(index): name for name, index in body.classes.items()}, pair)
            for pair in ('ventricular-area', 'atrial-area')} if body.action == 'identify' else {})
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
    scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
    try:
        collection = database().media
        assigned = collection.find_one(scope, {'identity': 1, 'chamber_contour_history': 1}) or {}
        identity = assigned.get('identity')
        if not identity:
            raise HTTPException(409, 'Assign a fetus before reviewing chamber classes')
        timestamp = datetime.now(timezone.utc)
        audit = {'classes': body.classes, 'action': body.action, 'reason': body.reason.strip(),
                 'mask_id': segmentation.get('mask_id'), 'region_id': segmentation.get('region_id'),
                 'version': segmentation.get('version'), 'label_map': segmentation['label_map'],
                 'reviewer': reviewer, 'timestamp': timestamp,
                 'pregnancy': identity['pregnancy'], 'fetus': identity['fetus']}
        events = []
        history = [entry for entry in assigned.get('chamber_contour_history', [])
                   if entry.get('pregnancy') == identity['pregnancy'] and entry.get('fetus') == identity['fetus']]
        superseded = {entry.get('supersedes') for entry in history if entry.get('supersedes')}
        if body.action == 'reject':
            decisions = [
                {**audit, 'measurement_id': entry['measurement_id'], 'state': 'rejected'}
                for entry in history if entry.get('measurement_id') not in superseded
                and entry.get('result', {}).get('label_map') == segmentation['label_map']
                and entry.get('result', {}).get('region_id') == segmentation.get('region_id')
            ]
            for decision in decisions:
                decision.pop('label_map')
            update = {'$push': {'chamber_class_reviews': audit}}
            if decisions:
                update['$push']['measurement_review_history'] = {'$each': decisions}
            if not collection.update_one({**scope, 'identity': identity}, update).matched_count:
                raise HTTPException(409, 'Fetus assignment changed; reload before saving')
            return {'success': True, 'data': {'action': 'reject', 'review_details': {
                'reviewer': reviewer, 'timestamp': timestamp, 'reason': body.reason.strip()}}}
        calibration = None
        area_scale = 1
        if segmentation.get('bounds'):
            from .measurements import validated_spacing

            x, y, width, height = segmentation['bounds']
            regions = (analysis.get('metadata') or {}).get('spatial_regions') or []
            overlapping = [region for region in regions
                           if (region['bounds'][0] <= x + width - 1 and region['bounds'][2] >= x
                               and region['bounds'][1] <= y + height - 1 and region['bounds'][3] >= y)]
            if len(overlapping) == 1:
                candidate = overlapping[0]
                left, top, right, bottom = candidate['bounds']
                if left <= x and top <= y and right >= x + width - 1 and bottom >= y + height - 1:
                    try:
                        sx, sy = validated_spacing(candidate)
                        area_scale = sx * sy
                        calibration = candidate
                    except ValueError:
                        pass
        for name in sorted(names - {'Background'}):
            result = {'name': name + ' area', 'value': counts[name] * area_scale,
                      'unit': 'mm²' if calibration else 'pixels²', 'image_id': media_id,
                      'region_id': segmentation.get('region_id'), 'anatomical_view': 'Four-chamber view',
                      'method': 'reviewer-labelled segmentation pixel count', 'source': segmentation.get('version'),
                      'mask_class': body.classes[name], 'label_map': segmentation['label_map'],
                      'verified': False, 'calibration': calibration}
            previous = next((entry for entry in reversed(history) if entry.get('measurement_id') not in superseded
                             and entry.get('result', {}).get('name') == name + ' area'
                             and entry['result'].get('method') == result['method']
                             and entry['result'].get('region_id') == result['region_id']), None)
            events.append({'measurement_id': uuid4().hex, 'result': result, 'reviewer': reviewer,
                           'timestamp': timestamp, 'reason': body.reason.strip(), 'supersedes': previous['measurement_id'] if previous else None,
                           'pregnancy': identity['pregnancy'], 'fetus': identity['fetus']})
        update = {'$push': {'chamber_contour_history': {'$each': events},
                            'chamber_class_reviews': audit}}
        query = {**scope, 'identity': identity}
        replaced = [event['supersedes'] for event in events if event['supersedes']]
        if replaced:
            query['chamber_contour_history.supersedes'] = {'$nin': replaced}
        if not collection.update_one(query, update).matched_count:
            raise HTTPException(409, 'Fetus assignment changed; reload before saving')
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not save chamber class review') from exc
    anatomical_counts = {name: counts[name] for name in names - {'Background'}}
    return {'success': True, 'data': {
        'action': 'identify',
        'measurement_ids': [event['measurement_id'] for event in events],
        'counts': counts,
        'anatomical_channels': {str(index): name for name, index in body.classes.items()},
        'anatomical_pixel_counts': anatomical_counts,
        'area_ratios': same_frame_area_ratios(anatomical_counts, mask_quality),
        'pair_overlays': pair_overlays,
        'calibrated_areas_mm2': ({name: counts[name] * area_scale for name in names - {'Background'}} if calibration else None),
        'quality_control': mask_quality,
        'background_channel': background,
        'measurement_status': 'Research candidate',
        'mapping_source': 'Image-specific authenticated reviewer correction',
        'review_details': {'reviewer': reviewer, 'timestamp': timestamp, 'reason': body.reason.strip()},
    }}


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
    region_id: int | None = Field(default=None, ge=1)
    anatomical_view: str = Field(default='', max_length=100)
    cardiac_phase: Literal['systole', 'diastole', 'unknown'] = 'unknown'
    supersedes: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')
    reason: str = Field(default='', max_length=1000)
    model_version: str | None = None
    checkpoint_sha256: str | None = None


@router.post('/images/{media_id}/landmark-distance')
def measure_landmarks(media_id: int, landmarks: LandmarkDistance, authorization: str | None = Header(None)):
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()

    data = calculate_landmark_measurement(media_id, landmarks, analysis)
    reason = landmarks.reason
    if landmarks.model_version:
        data['model_version'] = landmarks.model_version
        if landmarks.checkpoint_sha256:
            data['checkpoint_sha256'] = landmarks.checkpoint_sha256
        data['source'] = 'Reviewed-checkpoint landmark prediction; unverified research candidate'
        data['research_candidate'] = True
        reason = reason or 'Model-generated candidate'
    if isinstance(authorization, str) and authorization:
        data = save_measurement_evidence(item, data, authorization, landmarks.supersedes, reason)
    return {'success': True, 'data': data}


def calculate_landmark_measurement(media_id, landmarks, analysis):
    from .measurements import cardiac_axis_degrees, distance_mm, distance_pixels, validated_spacing

    if landmarks.label == 'Cardiac axis angle' and landmarks.reference is None:
        raise HTTPException(422, 'Cardiac axis requires a vertex and two axis endpoints')
    if landmarks.label != 'Cardiac axis angle' and landmarks.reference is not None:
        raise HTTPException(422, 'Only cardiac axis accepts a reference endpoint')
    points = (landmarks.start, landmarks.end)
    if landmarks.reference is not None:
        points += (landmarks.reference,)
    if len(set(points)) != len(points):
        raise HTTPException(422, 'Select distinct landmarks')
    panels = (analysis.get('montage') or {}).get('regions', [])
    if len(panels) > 1 and landmarks.region_id is None:
        raise HTTPException(422, 'Select an anatomical panel before placing landmarks')
    if landmarks.region_id is not None:
        panel = next((panel for panel in panels if panel['id'] == landmarks.region_id), None)
        if not panel or landmarks.anatomical_view not in VIEWS:
            raise HTTPException(422, 'Select an anatomical panel and view')
        x, y, width, height = panel['bounds']
        if not all(x <= px < x + width and y <= py < y + height for px, py in points):
            raise HTTPException(422, 'All landmarks must lie inside the selected anatomical panel')
    metadata = analysis.get('metadata') or {}
    image_width, image_height = metadata.get('width', 0), metadata.get('height', 0)
    if not image_width or not image_height or any(not (0 <= px < image_width and 0 <= py < image_height) for px, py in points):
        raise HTTPException(422, 'All landmarks must lie inside the source image')
    if landmarks.label != 'Landmark distance' and landmarks.anatomical_view not in VIEWS:
        raise HTTPException(422, 'Confirm an anatomical view before measuring landmarks')
    allowed_views = LANDMARK_VIEWS.get(landmarks.label)
    if allowed_views and landmarks.anatomical_view not in allowed_views:
        raise HTTPException(422, f"{landmarks.label} requires one of these views: {', '.join(sorted(allowed_views))}")
    regions = metadata.get('spatial_regions', [])
    matching = []
    for region in regions:
        left, top, right, bottom = region['bounds']
        if all(left <= x <= right and top <= y <= bottom for x, y in points):
            matching.append(region)
    if len(matching) > 1:
        raise HTTPException(422, 'Landmarks overlap multiple calibration regions; select a single unambiguous region')
    region = matching[0] if matching else None
    try:
        checked_spacing = validated_spacing(region) if region else None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if landmarks.reference is None:
        if region:
            value = distance_mm(*points, checked_spacing)
            unit = 'mm'
        else:
            value = distance_pixels(*points)
            unit = 'pixels'
    else:
        if not region:
            raise HTTPException(422, 'A calibrated region is required for a geometric cardiac-axis angle')
        spacing = checked_spacing
        origin, direction, reference = points
        vectors = [((end[0] - origin[0]) * spacing[0], (origin[1] - end[1]) * spacing[1])
                   for end in (direction, reference)]
        value = abs(cardiac_axis_degrees(*vectors))
        unit = 'degrees'
    data = {
        'image_id': media_id, 'label': landmarks.label, 'name': landmarks.label, 'value': value, 'unit': unit,
        'source': 'Manual landmarks in original image coordinates',
        'method': 'calibrated-distance' if unit == 'mm' else 'pixel-distance' if unit == 'pixels' else 'unsigned-landmark-angle',
        'points': points, 'calibration': region, 'verified': False,
        'research_candidate': unit == 'pixels', 'cardiac_phase': landmarks.cardiac_phase,
        'region_id': landmarks.region_id, 'anatomical_view': landmarks.anatomical_view,
    }
    return data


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


class PanelReview(BaseModel):
    view: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=300)


@router.put('/images/{media_id}/panels/{region_id}/review')
def review_panel(media_id: int, region_id: int, body: PanelReview, authorization: str | None = Header(None)):
    from datetime import datetime, timezone
    from pymongo.errors import PyMongoError
    from .longitudinal import database
    reviewer = reviewer_identity(authorization)
    if body.view not in VIEWS or not body.reason.strip():
        raise HTTPException(422, 'Select a supported view and enter a review reason')
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()
    panel = next((r for r in (analysis.get('montage') or {}).get('regions', []) if r['id'] == region_id), None)
    if not panel:
        raise HTTPException(404, 'Panel is unavailable')
    try:
        collection = database().media
        scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
        assigned = collection.find_one(scope, {'identity': 1})
        if not assigned or not assigned.get('identity'):
            raise HTTPException(409, 'Assign a fetus before reviewing a panel')
        identity = assigned['identity']
        event = {'region_id': region_id, 'bounds': panel['bounds'], 'view': body.view, 'reason': body.reason.strip(),
                 'reviewer': reviewer, 'timestamp': datetime.now(timezone.utc), 'pregnancy': identity['pregnancy'], 'fetus': identity['fetus']}
        if not collection.update_one({**scope, 'identity': identity}, {'$push': {'panel_review_history': event}}).matched_count:
            raise HTTPException(409, 'Fetus assignment changed; reload before saving')
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not save panel review') from exc
    return {'success': True, 'data': event}


@router.get('/images/{media_id}/panels/reviews')
def panel_review_history(media_id: int, authorization: str | None = Header(None)):
    from pymongo.errors import PyMongoError
    from .longitudinal import database
    reviewer_identity(authorization)
    conn, item, _ = record(media_id)
    conn.close()
    try:
        doc = database().media.find_one({'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}, {'identity': 1, 'panel_review_history': 1}) or {}
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not load panel reviews') from exc
    identity = doc.get('identity') or {}
    return {'success': True, 'data': [event for event in doc.get('panel_review_history', []) if event.get('pregnancy') == identity.get('pregnancy') and event.get('fetus') == identity.get('fetus')]}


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
    conn, item, _ = record(media_id)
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
    region_id: int | None = Field(default=None, ge=1)
    anatomical_view: str = Field(default='', max_length=100)
    supersedes: list[str] = Field(default_factory=list, max_length=3)
    reason: str = Field(default='', max_length=1000)


def save_measurement_evidence(item, data, authorization, supersedes=None, reason=''):
    return save_measurement_batch(item, [data], authorization, supersedes, reason)[0]


def save_measurement_batch(item, rows, authorization, supersedes=None, reason=''):
    data = rows[0]
    from datetime import datetime, timezone
    from uuid import uuid4
    from pymongo.errors import PyMongoError
    from .longitudinal import database

    reviewer = reviewer_identity(authorization)
    scope = {'_id': item['id'], 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
    try:
        collection = database().media
        document = collection.find_one(scope, {'identity': 1, 'chamber_contour_history': 1}) or {}
        identity = document.get('identity')
        if not identity:
            raise HTTPException(409, 'Assign a fetus before saving measurements')
        assignment = {'pregnancy': identity['pregnancy'], 'fetus': identity['fetus']}
        query = {**scope, 'identity': identity}
        if supersedes:
            previous = next((entry for entry in document.get('chamber_contour_history', [])
                             if entry.get('measurement_id') == supersedes and all(entry.get(k) == v for k, v in assignment.items())), None)
            if not reason.strip() or not previous or any((previous['result'].get(k) or ('polygon-area' if k == 'method' else None)) != (data.get(k) or None) for k in ('name', 'region_id', 'anatomical_view', 'method')):
                raise HTTPException(422, 'A correction requires the same measurement context and a reason')
            query['chamber_contour_history.supersedes'] = {'$ne': supersedes}
        timestamp = datetime.now(timezone.utc)
        events = [{'measurement_id': uuid4().hex, 'result': row, 'reviewer': reviewer,
                   'timestamp': timestamp, 'supersedes': supersedes, 'reason': reason.strip(),
                   **assignment} for row in rows]
        payload = events[0] if len(events) == 1 else {'$each': events}
        # Keep the existing history field so previously saved chamber records remain available.
        if not collection.update_one(query, {'$push': {'chamber_contour_history': payload}}).matched_count:
            raise HTTPException(409, 'Measurement or fetus assignment changed; reload before saving')
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not save measurement evidence') from exc
    return [{**event['result'], 'measurement_id': event['measurement_id'], 'saved_by': reviewer}
            for event in events]


class ChamberContour(BaseModel):
    chamber: Literal['Left ventricle', 'Right ventricle', 'Left atrium', 'Right atrium']
    points: list[tuple[int, int]] = Field(min_length=3, max_length=300)
    region_id: int | None = Field(default=None, ge=1)
    anatomical_view: str = Field(default='', max_length=100)
    cardiac_phase: Literal['systole', 'diastole'] | None = None
    supersedes: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')
    reason: str = Field(default='', max_length=1000)
    model_version: str | None = None
    checkpoint_sha256: str | None = None


class ChamberPair(BaseModel):
    pair: Literal['ventricles', 'atria']
    first: list[tuple[int, int]] = Field(min_length=3, max_length=300)
    second: list[tuple[int, int]] = Field(min_length=3, max_length=300)
    region_id: int | None = Field(default=None, ge=1)
    anatomical_view: Literal['Four-chamber view']
    cardiac_phase: Literal['systole', 'diastole', 'unknown'] = 'unknown'


class ChamberAnnotationSubmission(BaseModel):
    region_id: int = Field(ge=1)
    anatomical_view: Literal['Four-chamber view']
    cardiac_phase: Literal['systole', 'diastole', 'unknown'] = 'unknown'
    contours: dict[str, list[tuple[int, int]]]
    source_dataset: Literal['FOCUS']
    source_license: Literal['CC-BY-4.0']
    source_image_id: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=1000)
    supersedes: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')


class ChamberAnnotationDecision(BaseModel):
    state: Literal['approved', 'rejected']
    reason: str = Field(min_length=1, max_length=1000)


@router.post('/images/{media_id}/chamber-annotations')
def save_chamber_annotation(media_id: int, body: ChamberAnnotationSubmission,
                            authorization: str | None = Header(None)):
    """Save a named five-class annotation draft with reviewer and patient provenance."""
    from datetime import datetime, timezone
    from hashlib import sha256
    from uuid import uuid4
    from pymongo.errors import PyMongoError
    from .chamber_annotations import CLASS_MAPPING, mask_preview_data_url, rasterize_chamber_contours
    from .longitudinal import database

    reviewer = reviewer_identity(authorization)
    if not body.reason.strip():
        raise HTTPException(422, 'Enter an annotation reason')
    conn, item, image_path = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()
    metadata = analysis.get('metadata') or {}
    regions = (analysis.get('montage') or {}).get('regions') or []
    panel = next((entry for entry in regions if entry.get('id') == body.region_id), None)
    if not panel:
        raise HTTPException(422, 'Select an available four-chamber panel')
    archive_path = os.environ.get('ECHO_FOCUS_DATASET_ARCHIVE')
    if not archive_path or not os.path.isfile(archive_path):
        raise HTTPException(503, 'FOCUS provenance verification is unavailable; configure ECHO_FOCUS_DATASET_ARCHIVE')
    try:
        from .image_processing import load_image
        from .chamber_annotations import verify_focus_source
        source_pixels, _ = load_image(image_path)
        verified_source_id = verify_focus_source(archive_path, body.source_image_id, source_pixels)
    except (OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        mask = rasterize_chamber_contours(
            body.contours, (metadata.get('width', 0), metadata.get('height', 0)), panel['bounds'])
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    assignment = None
    scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
    try:
        collection = database().media
        document = collection.find_one(scope, {'identity': 1, 'chamber_annotation_history': 1}) or {}
        identity = document.get('identity') or {}
        if not identity:
            raise HTTPException(409, 'Assign this image to a fetus before saving training annotations')
        assignment = {'pregnancy': identity['pregnancy'], 'fetus': identity['fetus']}
        history = [entry for entry in document.get('chamber_annotation_history', [])
                   if entry.get('pregnancy') == assignment['pregnancy'] and entry.get('fetus') == assignment['fetus']]
        superseded_ids = {entry.get('supersedes') for entry in history if entry.get('supersedes')}
        current = [entry for entry in history if entry.get('annotation_id') not in superseded_ids
                   and entry.get('region_id') == body.region_id
                   and entry.get('cardiac_phase') == body.cardiac_phase]
        previous = None
        if body.supersedes:
            previous = next((entry for entry in current if entry.get('annotation_id') == body.supersedes), None)
            if not previous:
                raise HTTPException(409, 'The annotation changed; reload the saved contours before editing')
        elif current:
            raise HTTPException(409, 'A contour set already exists for this panel and phase; edit that annotation')
        timestamp = datetime.now(timezone.utc)
        annotation_id = uuid4().hex
        group_id = sha256(str(item['patient_id']).encode('utf-8')).hexdigest()[:24]
        event = {
            'annotation_id': annotation_id, 'supersedes': body.supersedes,
            'contours': body.contours, 'class_mapping': CLASS_MAPPING,
            'mask_counts': {str(class_id): int((mask == class_id).sum()) for class_id in range(5)},
            'region_id': body.region_id, 'bounds': panel['bounds'],
            'image_size': [metadata['width'], metadata['height']],
            'anatomical_view': body.anatomical_view, 'cardiac_phase': body.cardiac_phase,
            'source_dataset': body.source_dataset, 'source_license': body.source_license,
            'source_image_id': verified_source_id,
            'review_status': 'pending', 'reason': body.reason.strip(),
            'reviewer': reviewer, 'timestamp': timestamp,
            'patient_group_id': group_id,
            'mask_preview': mask_preview_data_url(mask),
            **assignment,
        }
        query = {**scope, 'identity': identity}
        if previous:
            query['chamber_annotation_history.annotation_id'] = body.supersedes
            query['chamber_annotation_history.supersedes'] = {'$ne': body.supersedes}
        if not collection.update_one(query, {'$push': {'chamber_annotation_history': event}}).matched_count:
            raise HTTPException(409, 'Fetus assignment changed; reload before saving')
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not save chamber annotation') from exc
    return {'success': True, 'data': event}


@router.get('/images/{media_id}/chamber-annotations')
def get_chamber_annotations(media_id: int, authorization: str | None = Header(None)):
    """Retrieve the current fetus's saved annotations and their approval history."""
    from pymongo.errors import PyMongoError
    from .chamber_annotations import mask_preview_data_url, rasterize_chamber_contours
    from .longitudinal import database

    reviewer = reviewer_identity(authorization)
    conn, item, _ = record(media_id)
    conn.close()
    scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
    try:
        document = database().media.find_one(scope, {
            'identity': 1, 'chamber_annotation_history': 1, 'chamber_annotation_reviews': 1,
        }) or {}
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not retrieve chamber annotations') from exc
    identity = document.get('identity') or {}
    if not identity:
        return {'success': True, 'data': {'annotations': [], 'reviewer': reviewer}}
    assigned = [event for event in document.get('chamber_annotation_history', [])
                if event.get('pregnancy') == identity.get('pregnancy') and event.get('fetus') == identity.get('fetus')]
    superseded = {event.get('supersedes') for event in assigned if event.get('supersedes')}
    reviews = [event for event in document.get('chamber_annotation_reviews', [])
               if event.get('pregnancy') == identity.get('pregnancy') and event.get('fetus') == identity.get('fetus')]
    result = []
    for annotation in assigned:
        decisions = [event for event in reviews if event.get('annotation_id') == annotation.get('annotation_id')]
        entry = {**annotation,
                       'current': annotation.get('annotation_id') not in superseded,
                       'review': decisions[-1] if decisions else None}
        try:
            label_map = rasterize_chamber_contours(
                entry['contours'], entry['image_size'], entry['bounds'])
            entry['mask_preview'] = mask_preview_data_url(label_map)
        except (ValueError, KeyError, TypeError):
            entry['mask_preview'] = None
        result.append(entry)
    return {'success': True, 'data': {'annotations': result, 'reviewer': reviewer}}


@router.post('/images/{media_id}/chamber-annotations/{annotation_id}/review')
def review_chamber_annotation(media_id: int, annotation_id: str, body: ChamberAnnotationDecision,
                              authorization: str | None = Header(None)):
    """Append a provisioned cardiologist's approval or rejection for one mask."""
    from datetime import datetime, timezone
    from pymongo.errors import PyMongoError
    from .longitudinal import database

    reviewer = reviewer_identity(authorization)
    if len(annotation_id) != 32 or any(character not in '0123456789abcdef' for character in annotation_id) or not body.reason.strip():
        raise HTTPException(422, 'A valid annotation ID and review reason are required')
    conn, item, _ = record(media_id)
    conn.close()
    scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
    try:
        collection = database().media
        document = collection.find_one(scope, {'identity': 1, 'chamber_annotation_history': 1}) or {}
        identity = document.get('identity') or {}
        annotation = next((entry for entry in document.get('chamber_annotation_history', [])
                           if entry.get('annotation_id') == annotation_id
                           and entry.get('pregnancy') == identity.get('pregnancy')
                           and entry.get('fetus') == identity.get('fetus')), None)
        if not identity or not annotation:
            raise HTTPException(404, 'Chamber annotation not found for the assigned fetus')
        if any(entry.get('supersedes') == annotation_id for entry in document.get('chamber_annotation_history', [])):
            raise HTTPException(409, 'This annotation was superseded by a correction')
        if annotation.get('class_mapping') != {'Background': 0, 'Left ventricle': 1,
                                                'Right ventricle': 2, 'Left atrium': 3,
                                                'Right atrium': 4}:
            raise HTTPException(422, 'Annotation class mapping is invalid')
        event = {'annotation_id': annotation_id, 'state': body.state,
                 'reason': body.reason.strip(), 'reviewer': reviewer,
                 'timestamp': datetime.now(timezone.utc),
                 'pregnancy': identity['pregnancy'], 'fetus': identity['fetus']}
        query = {**scope, 'identity': identity,
                 'chamber_annotation_history.annotation_id': annotation_id,
                 'chamber_annotation_history.supersedes': {'$ne': annotation_id}}
        if not collection.update_one(query, {'$push': {'chamber_annotation_reviews': event}}).matched_count:
            raise HTTPException(409, 'Annotation or fetus assignment changed; reload before review')
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not save chamber annotation review') from exc
    return {'success': True, 'data': event}


class LandmarkPrediction(BaseModel):
    label: str
    anatomical_view: str
    region_id: int | None = None
    cardiac_phase: Literal['systole', 'diastole', 'unknown'] = 'unknown'
    save: bool = False


@router.post('/images/{media_id}/landmark-prediction')
def predict_landmarks(media_id: int, body: LandmarkPrediction, authorization: str | None = Header(None)):
    configured = os.getenv('ECHO_FETAL_LANDMARK_MANIFEST')
    if not configured:
        raise HTTPException(503, 'No evaluated landmark checkpoint is configured')
    conn, item, path = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()
    pixels, _ = load_image(path)
    result = predict_panel_measurement(media_id, body, pixels, analysis, configured)
    if body.save:
        result = save_measurement_evidence(item, result, authorization, None, 'Model-generated candidate')
    return {'success': True, 'data': result}


def predict_panel_measurement(media_id, body, pixels, analysis, configured, heatmap_cache=None):
    from .image_processing import normalise

    if body.anatomical_view not in LANDMARK_VIEWS.get(body.label, ()):
        raise HTTPException(422, 'Unsupported anatomical view for this measurement')
    panels = analysis['montage'].get('regions', [])
    height, width = pixels.shape[:2]
    left, top = 0, 0
    if body.region_id is not None:
        panel = next((panel for panel in panels if panel['id'] == body.region_id), None)
        if panel is None:
            raise HTTPException(422, 'Selected anatomical panel was not found')
        left, top, width, height = panel['bounds']
    elif len(panels) > 1:
        raise HTTPException(422, 'Select an anatomical panel before predicting landmarks')
    crop = pixels[top:top + height, left:left + width]
    if left < 0 or top < 0 or not crop.size or crop.shape[:2] != (height, width):
        raise HTTPException(422, 'Selected panel does not match the source image')
    try:
        from .landmark_inference import predict_endpoints
        prediction = predict_endpoints((normalise(crop) * 255).astype('uint8'), configured,
                                       body.anatomical_view, body.label, heatmap_cache)
    except (OSError, ValueError, KeyError, RuntimeError, ImportError) as exc:
        raise HTTPException(422, str(exc)) from exc
    local_points = prediction['points']
    if not all(0 <= x < width and 0 <= y < height for x, y in local_points):
        raise HTTPException(422, 'Predicted landmarks lie outside the selected panel')
    points = [[x + left, y + top] for x, y in local_points]
    request = LandmarkDistance(start=points[0], end=points[1],
                               reference=points[2] if len(points) == 3 else None,
                               label=body.label, region_id=body.region_id,
                               anatomical_view=body.anatomical_view, cardiac_phase=body.cardiac_phase)
    result = calculate_landmark_measurement(media_id, request, analysis)
    from PIL import Image, ImageDraw
    from .focus_preprocess import image_data_url
    import numpy as np

    overlay = Image.fromarray((normalise(crop) * 255).astype('uint8')).convert('RGB')
    draw = ImageDraw.Draw(overlay)
    for endpoint in local_points[1:]:
        draw.line([tuple(local_points[0]), tuple(endpoint)], fill='#2dd4bf', width=2)
    result.update(prediction, points=points, overlay=image_data_url(np.asarray(overlay), mode='RGB'))
    result['source'] = 'Reviewed-checkpoint landmark prediction; unverified research candidate'
    return result


@router.get('/images/{media_id}/landmark-training/labels')
def export_landmark_labels(media_id: int, authorization: str | None = Header(None)):
    """Export current approved manual endpoints without copying ultrasound files."""
    from hashlib import sha256

    history = measurement_review_history(media_id, authorization)['data']
    entries = history['measurements']
    decisions = {event['measurement_id']: event for event in history['reviews']}
    superseded = {entry.get('supersedes') for entry in entries}
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()
    panels = analysis['montage'].get('regions', [])
    group = sha256(str(item['patient_id']).encode()).hexdigest()
    samples = []
    landmark_names = set()
    for entry in entries:
        key = entry['measurement_id']
        result = entry['result']
        review = decisions.get(key, {})
        if key in superseded or review.get('state') != 'approved':
            continue
        if (result.get('model_version') or result.get('checkpoint_sha256')
                or result.get('research_candidate')
                or entry.get('reason') == 'Model-generated candidate'
                or result.get('source') != 'Manual landmarks in original image coordinates'):
            continue
        label, view = result.get('name'), result.get('anatomical_view')
        points = result.get('points') or []
        if (result.get('method') != 'calibrated-distance' or len(points) != 2
                or view not in LANDMARK_VIEWS.get(label, ())):
            continue
        # Caliper endpoint order is geometric because the editor has no anatomical endpoint roles.
        ordered = sorted(points, key=lambda point: (point[0], point[1]))
        region_id = result.get('region_id')
        bounds = None
        if region_id is not None:
            panel = next((panel for panel in panels if panel['id'] == region_id), None)
            if panel is None:
                continue
            bounds = panel['bounds']
            x, y, width, height = bounds
            ordered = [[px - x, py - y] for px, py in ordered]
            if not all(0 <= px < width and 0 <= py < height for px, py in ordered):
                continue
        names = [f'{view}/{label}/endpoint-{index}' for index in (1, 2)]
        landmark_names.update(names)
        samples.append({
            'image': (f'images/{media_id}-panel-{region_id}.png' if bounds else f'images/{media_id}.png'),
            'source_bounds': bounds, 'landmarks': dict(zip(names, ordered)),
            'patient_group_id': group, 'review_status': 'approved',
            'reviewer': review['reviewer'], 'annotation_id': key,
            'anatomical_view': view, 'region_id': result.get('region_id'),
            **({'spacing_xy_mm': result['calibration']['mm_per_pixel_xy']}
               if (result.get('calibration') or {}).get('mm_per_pixel_xy') else {}),
        })
    return {'format_version': 1, 'landmark_names': sorted(landmark_names), 'samples': samples}


@router.get('/images/{media_id}/landmark-training/archive')
def export_landmark_archive(media_id: int, authorization: str | None = Header(None)):
    """Package approved labels with their exact coordinate-aligned source image."""
    import io
    import zipfile
    from fastapi.responses import Response
    from PIL import Image
    from .image_processing import normalise

    manifest = export_landmark_labels(media_id, authorization)
    if not manifest['samples']:
        raise HTTPException(404, 'No current approved landmark labels are available')
    conn, _, path = record(media_id)
    conn.close()
    pixels, _ = load_image(path)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
        written = set()
        for sample in manifest['samples']:
            filename = sample['image']
            if filename in written:
                continue
            crop = pixels
            if sample.get('source_bounds'):
                x, y, width, height = sample['source_bounds']
                crop = pixels[y:y + height, x:x + width]
                if x < 0 or y < 0 or crop.shape[:2] != (height, width):
                    raise HTTPException(422, 'Annotated panel no longer matches the source image')
            image_bytes = io.BytesIO()
            Image.fromarray((normalise(crop) * 255).astype('uint8')).save(image_bytes, format='PNG')
            output.writestr(filename, image_bytes.getvalue())
            written.add(filename)
        output.writestr('dataset.json', json.dumps(manifest, indent=2))
    return Response(archive.getvalue(), media_type='application/zip',
                    headers={'Content-Disposition': f'attachment; filename="landmark-labels-{media_id}.zip"'})


@router.get('/chamber-training/export')
def export_chamber_training_dataset(authorization: str | None = Header(None)):
    """Export only current, approved FOCUS annotations as image/mask pairs."""
    import io
    import zipfile
    from hashlib import sha256
    from fastapi.responses import Response
    import numpy as np
    from .chamber_annotations import CLASS_MAPPING, png_bytes, rasterize_chamber_contours, verify_focus_source
    from .image_processing import load_image
    from .focus_review import SOURCE_URL, approved_batch_rows, archive_path, patient_groups
    from .longitudinal import database

    reviewer_identity(authorization)
    groups, grouping_provenance = patient_groups()
    try:
        store = database(required=False)
        documents = list(store.media.find(
            {'chamber_annotation_history': {'$exists': True}},
            {'identity': 1, 'chamber_annotation_history': 1, 'chamber_annotation_reviews': 1,
             'patient_id': 1, 'visit_id': 1},
        )) if store is not None else []
    except Exception as exc:
        raise HTTPException(503, 'Could not load reviewed chamber annotations') from exc

    archive = io.BytesIO()
    samples = []
    exported_sources = set()

    def write_sample(output, annotation, decision, pixels):
        source_id = annotation['source_image_id']
        if source_id in exported_sources:
            raise HTTPException(409, f'Multiple approved contour sets for {source_id}; keep one current approved mask')
        x, y, width, height = annotation['bounds']
        panel = np.asarray(pixels)[y:y + height, x:x + width]
        mask = rasterize_chamber_contours(
            annotation['contours'], (pixels.shape[1], pixels.shape[0]), annotation['bounds'])
        annotation_id = annotation['annotation_id']
        sample_id = sha256(annotation_id.encode('ascii')).hexdigest()[:20]
        image_name, mask_name = f'images/{sample_id}.png', f'masks/{sample_id}.png'
        output.writestr(image_name, png_bytes(panel))
        output.writestr(mask_name, png_bytes(mask))
        samples.append({
            'annotation_id': annotation_id,
            'image': image_name,
            'mask': mask_name,
            'patient_group_id': groups[source_id],
            'review_status': 'approved',
            'reviewer': decision['reviewer'],
            'reviewed_at': str(decision['timestamp']),
            'review_reason': decision['reason'],
            'source_dataset': 'FOCUS',
            'source_license': 'CC-BY-4.0',
            'source_image_id': source_id,
            'anatomical_view': annotation['anatomical_view'],
            'cardiac_phase': annotation['cardiac_phase'],
        })
        exported_sources.add(source_id)

    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as output:
        for annotation, decision, pixels in approved_batch_rows(groups):
            write_sample(output, annotation, decision, pixels)
        for document in documents:
            media_id = document.get('_id')
            identity = document.get('identity') or {}
            annotations = [entry for entry in document.get('chamber_annotation_history', [])
                           if entry.get('pregnancy') == identity.get('pregnancy')
                           and entry.get('fetus') == identity.get('fetus')]
            superseded = {entry.get('supersedes') for entry in annotations if entry.get('supersedes')}
            reviews = [entry for entry in document.get('chamber_annotation_reviews', [])
                       if entry.get('pregnancy') == identity.get('pregnancy')
                       and entry.get('fetus') == identity.get('fetus')]
            for annotation in annotations:
                annotation_id = annotation.get('annotation_id')
                if annotation_id in superseded or not identity or annotation.get('source_image_id') not in groups:
                    continue
                if annotation.get('source_dataset') != 'FOCUS' or annotation.get('source_license') != 'CC-BY-4.0':
                    continue
                decisions = [event for event in reviews if event.get('annotation_id') == annotation_id]
                if not decisions or decisions[-1].get('state') != 'approved':
                    continue
                conn, item, path = record(int(media_id))
                conn.close()
                if str(item['patient_id']) != str(document.get('patient_id')) or str(item['visit_id']) != str(document.get('visit_id')):
                    continue
                try:
                    pixels, _ = load_image(path)
                    verify_focus_source(archive_path(), annotation['source_image_id'], pixels)
                    write_sample(output, annotation, decisions[-1], pixels)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        if not samples:
            raise HTTPException(404, 'No current, approved FOCUS masks with verified patient grouping are available to export')
        dataset_manifest = {
            'format_version': 1,
            'dataset': 'FOCUS',
            'source_url': SOURCE_URL,
            'license': 'CC-BY-4.0',
            'patient_grouping': grouping_provenance,
            'class_mapping': CLASS_MAPPING,
            'class_mapping_verified': True,
            'mapping_source': 'Reviewer-drawn named chamber contours; background is unpainted panel area',
            'samples': samples,
        }
        output.writestr('dataset.json', json.dumps(dataset_manifest, indent=2))
    archive.seek(0)
    return Response(archive.getvalue(), media_type='application/zip',
                    headers={'Content-Disposition': 'attachment; filename="focus-chamber-annotations.zip"'})


@router.post('/images/{media_id}/chamber-contour')
def measure_chamber_contour(media_id: int, body: ChamberContour, authorization: str | None = Header(None)):
    from .measurements import chamber_area
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()
    metadata = analysis['metadata'] or {}
    panels = (analysis.get('montage') or {}).get('regions', [])
    if body.anatomical_view != 'Four-chamber view':
        raise HTTPException(422, 'Select a four-chamber view before tracing a chamber')
    if len(panels) > 1 and body.region_id is None:
        raise HTTPException(422, 'Select an anatomical panel')
    if body.region_id is not None:
        panel = next((item for item in panels if item['id'] == body.region_id), None)
        if not panel:
            raise HTTPException(422, 'Selected panel is unavailable')
        x, y, w, h = panel['bounds']
        if not all(x <= px < x + w and y <= py < y + h for px, py in body.points):
            raise HTTPException(422, 'Contour must lie inside the selected panel')
    try:
        result = chamber_area(body.points, metadata.get('spatial_regions', []), (metadata.get('width', 0), metadata.get('height', 0)))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    data = {**result, 'name': body.chamber + ' area', 'points': body.points,
            'image_id': media_id, 'region_id': body.region_id, 'anatomical_view': body.anatomical_view, 'cardiac_phase': body.cardiac_phase,
            'source': 'Manual contour in original image coordinates', 'method': 'polygon-area', 'verified': False}
    if authorization:
        data = save_measurement_evidence(item, data, authorization, body.supersedes, body.reason)
    return {'success': True, 'data': data}


@router.post('/images/{media_id}/chamber-area-comparison')
def measure_chamber_pair(media_id: int, body: ChamberPair, authorization: str | None = Header(None)):
    """Calculate a same-panel chamber area ratio from two clinician-drawn contours."""
    from .measurements import chamber_area, ventricular_ratio
    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
    finally:
        conn.close()
    metadata = analysis.get('metadata') or {}
    panels = (analysis.get('montage') or {}).get('regions') or []
    panel = next((candidate for candidate in panels if candidate.get('id') == body.region_id), None) if body.region_id else None
    if panel is None and (body.region_id is not None or len(panels) > 1):
        raise HTTPException(422, 'Select a four-chamber panel before measuring chamber areas')
    if panel:
        x, y, width, height = panel['bounds']
        if any(not (x <= px < x + width and y <= py < y + height)
               for contour in (body.first, body.second) for px, py in contour):
            raise HTTPException(422, 'Both chamber contours must be inside the selected panel')
    if len(set(map(tuple, body.first))) < 3 or len(set(map(tuple, body.second))) < 3:
        raise HTTPException(422, 'Each chamber needs at least three distinct contour points')
    structures = (('Left ventricle', 'Right ventricle', 'LV/RV area ratio')
                  if body.pair == 'ventricles'
                  else ('Left atrium', 'Right atrium', 'LA/RA area ratio'))
    try:
        areas = [chamber_area(contour, metadata.get('spatial_regions', []),
                              (metadata.get('width', 0), metadata.get('height', 0)))
                 for contour in (body.first, body.second)]
        if areas[0]['unit'] != areas[1]['unit'] or areas[0]['calibration'] != areas[1]['calibration']:
            raise ValueError('Both contours must use the same image calibration')
        ratio = ventricular_ratio(areas[0]['value'], areas[1]['value'])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    rows = []
    for structure, contour, area in zip(structures[:2], (body.first, body.second), areas):
        rows.append({
            'name': structure + ' area', 'structure': structure, 'value': area['value'],
            'unit': area['unit'], 'calibration': area['calibration'],
            'image_id': media_id, 'region_id': body.region_id,
            'anatomical_view': body.anatomical_view, 'cardiac_phase': body.cardiac_phase,
            'source': 'Manual contour in original image coordinates',
            'method': 'paired-chamber-polygon-area', 'contours': [contour],
            'research_candidate': area['unit'] == 'pixels²', 'verified': False,
        })
    ratio_row = {
        'name': structures[2], 'value': ratio, 'unit': 'ratio', 'calibration': None,
        'image_id': media_id, 'region_id': body.region_id,
        'anatomical_view': body.anatomical_view, 'cardiac_phase': body.cardiac_phase,
        'source': 'Derived from the two same-frame chamber contours',
        'method': 'same-frame-area-ratio', 'contours': [body.first, body.second],
        'annotation_coordinates': {'contours': [body.first, body.second]},
        'research_candidate': True, 'verified': False,
    }
    rows.append(ratio_row)
    if authorization:
        rows = save_measurement_batch(item, rows, authorization)
    return {'success': True, 'data': {'measurements': rows, 'ratio': ratio,
            'ratio_name': structures[2], 'unit': areas[0]['unit'], 'verified': False}}


class MeasurementReview(BaseModel):
    state: Literal['approved', 'rejected']
    reason: str = Field(min_length=1, max_length=1000)


@router.post('/images/{media_id}/measurements/{measurement_id}/review')
def review_measurement(media_id: int, measurement_id: str, body: MeasurementReview, authorization: str | None = Header(None)):
    """Append an authenticated decision for an existing, unchanged contour record."""
    from datetime import datetime, timezone
    from pymongo.errors import PyMongoError
    from .longitudinal import database

    reviewer = reviewer_identity(authorization)
    if not body.reason.strip() or len(measurement_id) != 32 or any(c not in '0123456789abcdef' for c in measurement_id):
        raise HTTPException(422, 'A valid measurement and review reason are required')
    conn, item, _ = record(media_id)
    conn.close()
    scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
    try:
        collection = database().media
        document = collection.find_one(scope, {'identity': 1, 'chamber_contour_history': 1}) or {}
        identity = document.get('identity') or {}
        measurement = next((entry for entry in document.get('chamber_contour_history', []) if entry.get('measurement_id') == measurement_id and entry.get('pregnancy') == identity.get('pregnancy') and entry.get('fetus') == identity.get('fetus')), None)
        if not identity or not measurement:
            raise HTTPException(404, 'Measurement not found for the assigned fetus')
        if any(entry.get('supersedes') == measurement_id for entry in document.get('chamber_contour_history', [])):
            raise HTTPException(409, 'Review the corrected measurement instead')
        if body.state == 'approved' and measurement['result'].get('method') == 'unsigned-landmark-angle':
            raise HTTPException(422, 'An unsigned geometric angle cannot be approved as a clinical cardiac axis')
        if body.state == 'approved' and not measurement['result'].get('calibration'):
            raise HTTPException(422, 'Uncalibrated pixel areas cannot be approved as clinical measurements')
        event = {'measurement_id': measurement_id, 'state': body.state, 'reason': body.reason.strip(),
                 'reviewer': reviewer, 'timestamp': datetime.now(timezone.utc),
                 'pregnancy': identity['pregnancy'], 'fetus': identity['fetus']}
        if not collection.update_one({**scope, 'identity': identity, 'chamber_contour_history.measurement_id': measurement_id, 'chamber_contour_history.supersedes': {'$ne': measurement_id}}, {'$push': {'measurement_review_history': event}}).matched_count:
            raise HTTPException(409, 'Measurement or fetus assignment changed; reload before reviewing')
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not save measurement review') from exc
    return {'success': True, 'data': event}


@router.get('/images/{media_id}/measurements/review-history')
def measurement_review_history(media_id: int, authorization: str | None = Header(None)):
    from pymongo.errors import PyMongoError
    from .longitudinal import database

    reviewer_identity(authorization)
    conn, item, _ = record(media_id)
    conn.close()
    try:
        doc = database().media.find_one({'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}, {'identity': 1, 'chamber_contour_history': 1, 'measurement_review_history': 1}) or {}
    except PyMongoError as exc:
        raise HTTPException(503, 'Could not load measurement reviews') from exc
    identity = doc.get('identity') or {}
    def current(entries):
        return [entry for entry in entries if identity and entry.get('pregnancy') == identity.get('pregnancy') and entry.get('fetus') == identity.get('fetus')]
    return {'success': True, 'data': {'measurements': current(doc.get('chamber_contour_history', [])), 'reviews': current(doc.get('measurement_review_history', []))}}


class VentricularDimensions(BaseModel):
    left_mm: float = Field(gt=0, allow_inf_nan=False)
    right_mm: float = Field(gt=0, allow_inf_nan=False)


@router.post('/images/{media_id}/ventricular-ratio')
def calculate_ventricular_ratio(media_id: int, body: VentricularDimensions):
    from .measurements import ventricular_ratio

    conn, item, _ = record(media_id)
    conn.close()
    return {'success': True, 'data': {
        'image_id': media_id, 'patient_id': item['patient_id'], 'visit_id': item['visit_id'],
        'name': 'Left/right ventricular dimension ratio',
        'value': ventricular_ratio(body.left_mm, body.right_mm), 'unit': 'ratio',
        'source': 'Calibrated manual landmark annotations', 'verified': False,
    }}


@router.post('/images/{media_id}/contours')
def measure_contours(media_id: int, body: CardiacContours, authorization: str | None = Header(None)):
    from .measurements import contour_measurement

    conn, item, _ = record(media_id)
    try:
        init_tables(conn)
        analysis = response(conn, item)
        metadata = analysis['metadata'] or {}
        regions = (analysis.get('montage') or {}).get('regions', [])
        if len(regions) > 1 and body.region_id is None:
            raise HTTPException(422, 'Select an anatomical panel before tracing contours')
        if body.region_id is not None:
            panel = next ( (region for region in regions if region['id'] == body.region_id), None)
            if not panel:
                raise HTTPException(422, 'Selected anatomical panel is unavailable')
            x, y, width, height = panel['bounds']
            if not all(x <= px < x + width and y <= py < y + height for px, py in body.heart + body.thorax):
                raise HTTPException(422, 'Both contours must remain inside the selected panel')
            if body.anatomical_view != 'Four-chamber view':
                raise HTTPException(422, 'Select a four-chamber view for cardiac and thoracic area tracing')
        try:
            size = (metadata.get('width'), metadata.get('height')) if metadata.get('format') in ('JPEG', 'PNG') else None
            data = contour_measurement(body.heart, body.thorax, metadata.get('spatial_regions', []), size)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        data.update(image_id=media_id, region_id=body.region_id, anatomical_view=body.anatomical_view,
                    contours={'heart': body.heart, 'thorax': body.thorax})
        measurement_ids = []
        if authorization:
            if data['calibration'] is None:
                raise HTTPException(422, 'Research pixel measurements cannot be saved as calibrated clinical measurements')
            from datetime import datetime, timezone
            from pymongo.errors import PyMongoError
            from .longitudinal import database

            reviewer = reviewer_identity(authorization)
            area_unit = 'mm²'
            evidence_records = [
                {'name': 'Cardiac area', 'value': data['heart_mm2'], 'unit': area_unit},
                {'name': 'Thoracic area', 'value': data['thorax_mm2'], 'unit': area_unit},
                {'name': 'Cardiothoracic area ratio', 'value': data['cardiothoracic_area_ratio'] * 100, 'unit': '%'},
            ]
            from uuid import uuid4

            try:
                collection = database().media
                scope = {'_id': media_id, 'patient_id': str(item['patient_id']), 'visit_id': str(item['visit_id'])}
                assigned = collection.find_one(scope, {'identity': 1, 'chamber_contour_history': 1}) or {}
                identity = assigned.get('identity')
                if not identity:
                    raise HTTPException(409, 'Assign a fetus before saving measurements')
                assignment = {key: identity[key] for key in ('pregnancy', 'fetus')}
                query = {**scope, 'identity': identity}
                previous_by_name = {}
                if body.supersedes:
                    if len(set(body.supersedes)) != 3 or not body.reason.strip():
                        raise HTTPException(422, 'Provide three distinct measurement IDs and a correction reason')
                    for entry in assigned.get('chamber_contour_history', []):
                        result = entry['result']
                        if (entry['measurement_id'] in body.supersedes
                            and all(entry.get(key) == value for key, value in assignment.items())
                            and result.get('method') == 'paired-contour-area'
                            and result.get('region_id') == body.region_id
                            and result.get('anatomical_view') == body.anatomical_view
                            and result.get('contours')):
                            previous_by_name[result['name']] = entry
                    if set(previous_by_name) != {row['name'] for row in evidence_records}:
                        raise HTTPException(409, 'Reload the current paired contour measurements before correcting them')
                    prior = list(previous_by_name.values())
                    if any(entry['result']['contours'] != prior[0]['result']['contours'] for entry in prior):
                        raise HTTPException(422, 'Select measurements from the same contour tracing')
                    query['chamber_contour_history.supersedes'] = {'$nin': body.supersedes}
                timestamp = datetime.now(timezone.utc)
                events = []
                for measurement in evidence_records:
                    measurement_id = uuid4().hex
                    measurement_ids.append(measurement_id)
                    evidence = {**data, **measurement, 'method': 'paired-contour-area', 'verified': False}
                    events.append({'measurement_id': measurement_id, 'result': evidence, **assignment,
                                   'timestamp': timestamp, 'reviewer': reviewer, 'reason': body.reason.strip(),
                                   'supersedes': previous_by_name.get(measurement['name'], {}).get('measurement_id')})
                document = {'heart': body.heart, 'thorax': body.thorax, 'result': data,
                            'timestamp': timestamp, 'reviewer': reviewer, **assignment}
                # Update all three measurements and the legacy summary in one write.
                updated = collection.update_one(query, {
                    '$push': {'chamber_contour_history': {'$each': events}, 'contour_history': document},
                    '$set': {'contours': document},
                })
            except PyMongoError as exc:
                raise HTTPException(503, 'Could not save contour measurement') from exc
            if not updated.matched_count:
                raise HTTPException(409, 'Assign a fetus before saving measurements')
            data.update(reviewer=reviewer, measurement_ids=measurement_ids)
        return {'success': True, 'data': data}
    finally:
        conn.close()


class ReferenceRequest(BaseModel):
    reference_id: str = Field(min_length=1, max_length=120)
    value: float = Field(allow_inf_nan=False)
    units: str = Field(min_length=1, max_length=30)
    name: str | None = None
    anatomical_view: str | None = None
    cardiac_phase: str | None = None
    measurement_method: str | None = None
    biometrics: dict[str, float] = Field(default_factory=dict)


@router.post('/scans/{scan_id}/z-score')
def calculate_z_score(scan_id: int, body: ReferenceRequest):
    from .references import evaluate_reference, validate_measurement_protocol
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
        if any(key in spec for key in ('name', 'anatomical_view', 'cardiac_phase', 'measurement_method')):
            validate_measurement_protocol(spec, body.model_dump())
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


class CineFunctionRequest(BaseModel):
    beats: list[int] = Field(default_factory=list, max_length=100)
    end_diastolic_frame: int | None = Field(default=None, ge=0)
    end_systolic_frame: int | None = Field(default=None, ge=0)
    ed_area: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    es_area: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    ed_dimension: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    es_dimension: float | None = Field(default=None, ge=0, allow_inf_nan=False)


@router.post('/images/{media_id}/cine/function')
def analyse_cine_function(media_id: int, body: CineFunctionRequest):
    from .cine import cine_metadata
    from .measurements import cine_measurements

    conn, item, path = record(media_id)
    conn.close()
    if not path.lower().endswith('.dcm'):
        raise HTTPException(422, 'Cardiac function analysis requires a DICOM cine')
    try:
        cine = cine_metadata(path)
        if not cine.get('timestamps_seconds'):
            raise ValueError('Usable DICOM acquisition timestamps are required')
        measurements = cine_measurements(cine['timestamps_seconds'], body.beats,
                                         body.end_diastolic_frame, body.end_systolic_frame,
                                         body.ed_area, body.es_area,
                                         body.ed_dimension, body.es_dimension)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'success': True, 'data': {'image_id': media_id, 'measurements': measurements,
                                      'verified': False, 'source': 'DICOM cine and explicit annotations'}}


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


@router.get('/research/model-evaluation')
def research_model_evaluation():
    from .research_status import model_evaluation

    return model_evaluation()


from .focus_review import router as focus_review_router

router.include_router(focus_review_router)
