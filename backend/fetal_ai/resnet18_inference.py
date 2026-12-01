"""Opt-in inference for the reviewed anatomical classifier."""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from .fcu_views import VIEWS, build_model

PREPROCESSING = 'grayscale-central-80x76-imagenet-224-v1'


def prepare_image(image):
    from torchvision.models import ResNet18_Weights

    width, height = image.size
    image = image.crop((round(width * .10), round(height * .12),
                        round(width * .90), round(height * .88))).convert('L').convert('RGB')
    return ResNet18_Weights.DEFAULT.transforms()(image)


def checked_manifest(path):
    path = Path(path).expanduser()
    spec = json.loads(path.read_text())
    if (spec.get('task') != 'verified-anatomical-view' or spec.get('architecture') != 'resnet18'
            or spec.get('classes') != list(VIEWS) or spec.get('preprocessing') != PREPROCESSING
            or spec.get('inference_enabled') is not True or not spec.get('approved_by')):
        raise ValueError('An explicitly approved anatomical ResNet18 manifest is required')
    weights = path.parent / spec['weights']
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    evaluation_path = path.parent / spec['evaluation']
    payload = evaluation_path.read_bytes()
    evaluation = json.loads(payload)
    if (digest != spec.get('sha256')
            or hashlib.sha256(payload).hexdigest() != spec.get('evaluation_sha256')
            or evaluation.get('checkpoint_sha256') != digest
            or evaluation.get('views') != list(VIEWS) or evaluation.get('preprocessing') != PREPROCESSING
            or evaluation.get('patient_independent') is not True or evaluation.get('split') != 'test'
            or not spec.get('dataset_sha256') or evaluation.get('dataset_sha256') != spec['dataset_sha256']):
        raise ValueError('Held-out evaluation does not match checkpoint and training dataset')
    recall_floor = float(spec['minimum_class_recall'])
    confidence = float(spec['minimum_confidence'])
    if not (0 < recall_floor <= 1 and .5 <= confidence <= 1):
        raise ValueError('Invalid acceptance thresholds')
    for view in VIEWS:
        metrics = evaluation['per_class'][view]
        recall = metrics.get('recall')
        if metrics['support'] < 1 or recall is None or not math.isfinite(recall) or not recall_floor <= recall <= 1:
            raise ValueError('Held-out class performance below the approved threshold')
    return weights, digest, confidence


@lru_cache(maxsize=2)
def load_anatomical_model(weights, digest):
    import torch
    model = build_model(pretrained=False)
    model.load_state_dict(torch.load(weights, weights_only=True, map_location='cpu'), strict=True)
    return model.eval()


def predict_view(pixels, manifest):
    import torch

    weights, digest, confidence = checked_manifest(manifest)
    array = np.asarray(pixels)
    if array.ndim != 2 or min(array.shape) < 16 or not np.isfinite(array).all() or array.min() < 0 or array.max() > 255:
        raise ValueError('Expected a finite grayscale ultrasound panel in [0, 255]')
    tensor = prepare_image(Image.fromarray(array.astype('uint8')))
    with torch.inference_mode():
        logits = load_anatomical_model(weights, digest)(tensor[None])[0]
        if logits.shape != (len(VIEWS),) or not torch.isfinite(logits).all():
            raise ValueError('Invalid anatomical ResNet18 output')
        scores = logits.softmax(0).tolist()
    if max(scores) < confidence:
        return {'status': 'Uncertain', 'reason': 'Below the configured confidence threshold', 'verified': False}
    return {'status': 'Research inference complete', 'scores': dict(zip(VIEWS, scores)),
            'model': 'ResNet18', 'checkpoint_sha256': digest, 'verified': False}
