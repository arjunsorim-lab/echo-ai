"""Optional inference for explicitly configured local research checkpoints."""
import json
import os
from functools import lru_cache
from pathlib import Path

from .image_processing import preprocess


@lru_cache(maxsize=4)
def load_model(manifest_path):
    import torch
    from .classification import ViewClassifier
    from .segmentation import UNet

    path = Path(manifest_path)
    config = json.loads(path.read_text())
    architecture = {'classifier': ViewClassifier, 'segmentation': UNet}[config['kind']]
    classes = config['classes']
    if not classes or len(set(classes)) != len(classes) or not config['version']:
        raise ValueError('Invalid model manifest')
    model = architecture(classes=len(classes))
    model.load_state_dict(torch.load(path.parent / config['weights'], weights_only=True, map_location='cpu'), strict=True)
    return model.eval(), config


def infer_region(pixels, kind):
    manifest = os.environ.get(f'ECHO_FETAL_{kind.upper()}_MANIFEST')
    fetalclip = os.environ.get('ECHO_FETAL_CLIP_MANIFEST') if kind == 'classifier' else None
    model_path = os.environ.get('FETALCLIP_MODEL_PATH')
    if kind == 'classifier' and model_path and not fetalclip:
        fetalclip = str(Path(model_path).expanduser().with_name('fetalclip-research.json'))
    if not manifest and not fetalclip:
        return {'status': 'Model unavailable'}
    try:
        if fetalclip:
            from .fetalclip import compare_prompts
            return compare_prompts(pixels, fetalclip)
        import torch
        model, config = load_model(manifest)
        if config['kind'] != kind:
            raise ValueError('Model kind does not match')
        tensor = torch.from_numpy(preprocess(pixels).copy())[None, None]
        with torch.inference_mode():
            logits = model(tensor)[0]
            if not torch.isfinite(logits).all():
                raise ValueError('Nonfinite output')
            if kind == 'classifier':
                scores = logits.softmax(0)
                prediction = {'scores': dict(zip(config['classes'], scores.tolist()))}
            else:
                prediction = {'mask': logits.argmax(0).tolist(), 'coordinate_space': '256 × 256 resized crop'}
        return {'status': 'Research inference complete', 'version': config['version'],
                'classes': config['classes'], **prediction}
    except (ImportError, OSError, KeyError, TypeError, ValueError, RuntimeError):
        return {'status': 'Model unavailable', 'reason': 'Local checkpoint could not be loaded or evaluated'}


def focus_segmentation(pixels):
    """Run on a user-identified four-chamber frame, never on an unlabeled montage."""
    import base64
    import cv2
    import numpy as np
    from .image_processing import normalise

    spec_path = os.environ.get('ECHO_FETAL_FOCUS_MANIFEST')
    if not spec_path:
        return {'status': 'Model unavailable'}
    try:
        import torch
        model, spec = load_focus(spec_path)
        if spec.get('architecture') == 'focus-v2':
            from .focus_preprocess import focus_canvas
            canvas, (x, y, w, h) = focus_canvas(pixels)
        else:
            height, width = pixels.shape
            scale = 256 / max(height, width)
            w, h = max(1, round(width * scale)), max(1, round(height * scale))
            x, y = (256 - w) // 2, (256 - h) // 2
            canvas = np.zeros((256, 256), dtype=np.float32)
            from PIL import Image
            raw = np.asarray(Image.fromarray(pixels).convert('L').resize((w, h), Image.Resampling.BILINEAR))
            canvas[y:y+h, x:x+w] = raw
            canvas = normalise(canvas)
        with torch.inference_mode():
            masks = (model(torch.from_numpy(canvas)[None, None])[0].sigmoid() >= 0.5).numpy()
        heart, thorax = masks[:, y:y+h, x:x+w]
        if not heart.any() or not thorax.any():
            return {'status': 'Insufficient segmentation evidence'}
        overlay = np.repeat((canvas[y:y+h, x:x+w] * 160).astype('uint8')[..., None], 3, axis=2)
        overlay[..., 2][heart] = 255
        overlay[..., 1][thorax] = 255
        ok, encoded = cv2.imencode('.png', overlay)
        ratio = float(heart.sum() / thorax.sum()) if np.all(~heart | thorax) else None
        return {'status': 'Research inference complete', 'version': spec['version'], 'verified': False,
                'overlay': 'data:image/png;base64,' + base64.b64encode(encoded).decode() if ok else None,
                'cardiothoracic_area_ratio': ratio, 'supported_regions': ['cardiac', 'thoracic']}
    except (ImportError, OSError, ValueError, RuntimeError, KeyError, TypeError):
        return {'status': 'Model unavailable'}


@lru_cache(maxsize=2)
def load_focus(spec_path):
    import hashlib
    import torch
    from .segmentation import FocusUNetV2, UNet

    path = Path(spec_path)
    spec = json.loads(path.read_text())
    weights = path.parent / spec['weights']
    with weights.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != spec['sha256']:
            raise ValueError('FOCUS checkpoint checksum mismatch')
    architecture = spec.get('architecture', 'legacy')
    if architecture not in ('legacy', 'focus-v2'):
        raise ValueError('Unsupported FOCUS architecture')
    model = FocusUNetV2() if architecture == 'focus-v2' else UNet(classes=2)
    model.load_state_dict(torch.load(weights, weights_only=True, map_location='cpu'))
    return model.eval(), spec
