"""Gated research heatmap inference; never substitute an untrained checkpoint."""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image
import torch

from .segmentation import UNet


@lru_cache(maxsize=2)
def load_weights(weights, checksum, channels):
    model = UNet(classes=channels)
    model.load_state_dict(torch.load(weights, map_location='cpu', weights_only=True), strict=True)
    return model.eval()


def decode_landmarks(heatmaps, names, requested, bounds, source_size):
    left, top, w, h = bounds
    width, height = source_size
    if not np.isfinite(heatmaps).all():
        raise ValueError('Nonfinite heatmap')
    points = []
    for name in requested:
        heatmap = heatmaps[names.index(name), top:top+h, left:left+w]
        if np.ptp(heatmap) <= 1e-6:
            raise ValueError('Landmark heatmap has no localised response')
        y, x = np.unravel_index(np.argmax(heatmap), heatmap.shape)
        if x in (0, w-1) or y in (0, h-1):
            raise ValueError('Landmark prediction touches the input boundary')
        points.append([min(width-1, round(x * width / w)), min(height-1, round(y * height / h))])
    if len(set(map(tuple, points))) != len(points):
        raise ValueError('Landmark endpoints coincide')
    return points


def adequate_coverage(metrics, min_patients):
    attempts, valid = metrics.get('attempted', 0), metrics.get('valid', 0)
    return (attempts > 0 and 0 <= valid <= attempts and valid / attempts >= .90
            and metrics.get('valid_patient_count', 0) >= min_patients)


def predict_endpoints(pixels, manifest_path, view, measurement, heatmap_cache=None):
    from .montage import LANDMARK_VIEWS
    if view not in LANDMARK_VIEWS.get(measurement, ()):
        raise ValueError('Unsupported anatomical view or measurement')
    path = Path(manifest_path).expanduser()
    spec = json.loads(path.read_text())
    if spec.get('inference_enabled') is not True or not spec.get('reviewer'):
        raise ValueError('Landmark checkpoint requires explicit reviewed inference approval')
    weights = path.parent / spec['weights']
    checksum = hashlib.sha256(weights.read_bytes()).hexdigest()
    if checksum != spec.get('sha256'):
        raise ValueError('Landmark checkpoint checksum does not match its manifest')
    evaluation = json.loads((path.parent / spec['evaluation']).read_text())
    min_patients = max(5, int(spec.get('min_patients', 5)))
    if (evaluation.get('sha256') != checksum or evaluation.get('split') != 'test'
            or evaluation.get('patient_count', 0) < min_patients):
        raise ValueError('A matching held-out landmark evaluation with adequate patient count is required')
    if not spec.get('dataset_sha256') or evaluation.get('dataset_sha256') != spec['dataset_sha256']:
        raise ValueError('Landmark evaluation dataset provenance is missing or mismatched')
    names, size = spec['names'], int(spec['size'])
    if evaluation.get('names') != names or evaluation.get('size') != size:
        raise ValueError('Landmark evaluation preprocessing or channel mapping mismatch')
    requested = [f'{view}/{measurement}/endpoint-{i}' for i in range(1, 4 if measurement == 'Cardiac axis angle' else 3)]
    if any(name not in names for name in requested):
        raise ValueError('Configured model does not support this view and measurement')
    unit = 'degrees' if measurement == 'Cardiac axis angle' else 'mm'
    metric = f'{view}/{measurement}'
    criterion = (spec.get('max_measurement_mae') or {}).get(metric)
    score = ((evaluation.get('per_measurement') or {}).get(metric) or {}).get(unit, {})
    if (not isinstance(criterion, (int, float)) or not math.isfinite(criterion) or criterion <= 0
            or not adequate_coverage(score, min_patients)
            or score.get('count', 0) < max(1, int(spec.get('min_landmark_count', 1)))
            or not isinstance(score.get('mae'), (int, float))
            or not math.isfinite(score['mae']) or not 0 <= score['mae'] <= criterion):
        raise ValueError(f'Matching held-out {unit} measurement accuracy criteria are required for {metric}')
    per_landmark = evaluation.get('per_landmark') or {}
    min_count = max(1, int(spec.get('min_landmark_count', 1)))
    max_error = float(spec.get('max_mean_error', 15.0))
    for name in requested:
        metrics = per_landmark.get(name) or {}
        if metrics.get('count', 0) < min_count or not adequate_coverage(metrics, min_patients):
            raise ValueError(f'Insufficient held-out evaluation coverage for {name}')
        mean_error = metrics.get('mean_error')
        if mean_error is None or not math.isfinite(mean_error) or not 0 <= mean_error <= max_error:
            raise ValueError(f'Landmark evaluation error exceeds threshold for {name}')
    array = np.asarray(pixels)
    if array.ndim != 2 or not array.size or not np.isfinite(array).all():
        raise ValueError('Expected finite grayscale source pixels')
    height, width = array.shape
    if array.min() < 0 or array.max() > 255:
        raise ValueError('Landmark model expects source grayscale values in [0, 255]')
    scale = min(size / width, size / height)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    left, top = (size-w)//2, (size-h)//2
    canvas = np.zeros((size, size), np.float32)
    canvas[top:top+h, left:left+w] = np.asarray(Image.fromarray(array.astype('uint8')).resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32) / 255
    key = (checksum, size, tuple(names), hashlib.sha256(canvas.tobytes()).digest())
    heatmaps = heatmap_cache.get(key) if heatmap_cache is not None else None
    if heatmaps is None:
        model = load_weights(weights, checksum, len(names))
        with torch.inference_mode():
            heatmaps = model(torch.from_numpy(canvas[None, None]))[0].numpy()
        if heatmap_cache is not None:
            heatmap_cache[key] = heatmaps
    if heatmaps.shape != (len(names), size, size) or not np.isfinite(heatmaps).all():
        raise ValueError('Invalid landmark model output')
    points = decode_landmarks(heatmaps, names, requested, (left, top, w, h), (width, height))
    return {'points': points, 'model_version': spec.get('version', checksum),
            'checkpoint_sha256': checksum, 'verified': False, 'research_candidate': True}
