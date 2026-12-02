"""Optional inference for explicitly configured local research checkpoints."""
import json
import logging
import os
from functools import lru_cache
from pathlib import Path

from .image_processing import preprocess

logger = logging.getLogger(__name__)


def failure(kind, exc):
    # The traceback stays in local backend logs. The client gets a safe reason.
    logger.exception("Fetal %s inference failed", kind)
    return {
        'status': 'Model unavailable',
        'reason': type(exc).__name__,
        'kind': kind,
        'verified': False,
    }


@lru_cache(maxsize=4)
def load_model(manifest_path):
    import torch
    from .classification import ViewClassifier
    from .segmentation import UNet

    path = Path(manifest_path).expanduser()
    config = json.loads(path.read_text(encoding='utf-8'))
    architecture = {'classifier': ViewClassifier, 'segmentation': UNet}[config['kind']]
    classes = config['classes']
    if not classes or len(set(classes)) != len(classes) or not config['version']:
        raise ValueError('Invalid model manifest')
    model = architecture(classes=len(classes))
    weights = path.parent / Path(config['weights']).expanduser()
    model.load_state_dict(torch.load(weights, weights_only=True, map_location='cpu'), strict=True)
    return model.eval(), config


def infer_region(pixels, kind):
    anatomical = os.environ.get('ECHO_FETAL_RESNET18_MANIFEST') if kind == 'classifier' else None
    if anatomical:
        try:
            from .resnet18_inference import predict_view
            return predict_view(pixels, anatomical)
        except (OSError, ValueError, TypeError, ImportError, RuntimeError, KeyError) as exc:
            return failure(kind, exc)
    manifest = os.environ.get(f'ECHO_FETAL_{kind.upper()}_MANIFEST')
    fetalclip = os.environ.get('ECHO_FETAL_CLIP_MANIFEST') if kind == 'classifier' else None
    model_path = os.environ.get('FETALCLIP_MODEL_PATH')
    if kind == 'classifier' and model_path and not fetalclip:
        fetalclip = str(Path(model_path).expanduser().with_name('fetalclip-research.json'))

    if not manifest and not fetalclip:
        return {
            'status': 'Model unavailable', 'verified': False,
            'reason': 'No research checkpoint manifest is configured',
            'kind': kind,
        }

    try:
        if fetalclip:
            # The FetalCLIP adapter retains its own licensing and validation rules.
            from .fetalclip import compare_prompts
            prediction = compare_prompts(pixels, str(Path(fetalclip).expanduser()))
            if not isinstance(prediction, dict):
                raise ValueError('Unexpected FetalCLIP result')
            return {**prediction, 'verified': False}

        import torch
        model, config = load_model(str(Path(manifest).expanduser()))
        if config['kind'] != kind:
            raise ValueError('Model kind does not match')
        tensor = torch.from_numpy(preprocess(pixels).copy())[None, None]
        with torch.inference_mode():
            logits = model(tensor)[0]
            if not torch.isfinite(logits).all():
                raise ValueError('Nonfinite output')
            if kind == 'classifier':
                if logits.ndim != 1 or logits.numel() != len(config['classes']):
                    raise ValueError('Classifier output does not match manifest classes')
                scores = logits.softmax(0)
                prediction = {'scores': dict(zip(config['classes'], scores.tolist()))}
            else:
                if logits.ndim != 3 or logits.shape[0] != len(config['classes']):
                    raise ValueError('Unexpected segmentation output shape')
                prediction = {
                    'mask': logits.argmax(0).tolist(),
                    'coordinate_space': '256 × 256 resized crop',
                }
        return {
            'status': 'Research inference complete', 'version': config['version'],
            'classes': config['classes'], 'verified': False, **prediction,
        }
    except (ImportError, OSError, KeyError, TypeError, ValueError, RuntimeError,
            AttributeError, IndexError, PermissionError) as exc:
        return failure(kind, exc)


FOCUS_PREPROCESS_VERSION = 1


def focus_cache_key():
    from hashlib import sha256
    configured = os.getenv('ECHO_FETAL_FOCUS_MANIFEST')
    if not configured:
        return None
    try:
        manifest = Path(configured).expanduser()
        raw = manifest.read_bytes()
        spec = json.loads(raw)
        checkpoint = manifest.parent / Path(spec['weights']).expanduser()
        with checkpoint.open('rb') as stream:
            actual = sha256(stream.read()).hexdigest()
        if actual != spec['sha256']:
            return None
        return f'{FOCUS_PREPROCESS_VERSION}:' + sha256(raw + actual.encode('ascii')).hexdigest()
    except (OSError, KeyError, ValueError, TypeError):
        return None


def focus_metrics(path, spec):
    try:
        data = json.loads(Path(path).with_name('evaluation.json').read_text())
        if data['sha256'] != spec['sha256'] or data['input_size'] != spec['input_size']:
            return None
        heart, thorax = data['dice_heart_thorax']
        return {'heart_dice': heart, 'thorax_dice': thorax,
                'ratio_mae_percentage_points': 100 * data['area_ratio_mae'],
                'test_images': data['split_sizes']['test']}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def focus_segmentation(pixels, *, mask_callback=None):
    """Run only on a user-identified four-chamber image or montage panel."""
    import base64
    from io import BytesIO
    from PIL import Image
    import numpy as np
    from .image_processing import normalise

    spec_path = os.environ.get('ECHO_FETAL_FOCUS_MANIFEST')
    if not spec_path:
        return {
            'status': 'Model unavailable', 'verified': False,
            'reason': 'ECHO_FETAL_FOCUS_MANIFEST is not configured',
        }

    try:
        import torch
        pixels = np.asarray(pixels)
        if pixels.ndim != 2 or not pixels.size or not np.isfinite(pixels).all():
            raise ValueError('FOCUS requires a finite grayscale frame')
        original_pixels = pixels.astype(np.uint8, copy=True)
        from .focus_preprocess import image_data_url, remove_margin_text
        pixels, text_cleanup = remove_margin_text(original_pixels)

        model, spec = load_focus(str(Path(spec_path).expanduser()), focus_cache_key())
        input_size = int(spec.get('input_size', 256))
        if input_size not in (256, 320, 384, 448, 512):
            raise ValueError('Unsupported FOCUS manifest input size')
        if spec.get('architecture') == 'focus-v2':
            from .focus_preprocess import focus_canvas
            canvas, (x, y, w, h) = focus_canvas(pixels, size=input_size)
        else:
            height, width = pixels.shape
            scale = input_size / max(height, width)
            w, h = max(1, round(width * scale)), max(1, round(height * scale))
            x, y = (input_size - w) // 2, (input_size - h) // 2
            canvas = np.zeros((input_size, input_size), dtype=np.float32)
            raw = np.asarray(Image.fromarray(pixels).convert('L').resize(
                (w, h), Image.Resampling.BILINEAR
            ))
            canvas[y:y + h, x:x + w] = raw
            canvas = normalise(canvas)

        canvas = np.ascontiguousarray(canvas, dtype=np.float32)
        if canvas.ndim != 2 or not np.isfinite(canvas).all():
            raise ValueError('Invalid FOCUS preprocessing canvas')
        if not (0 <= x < x + w <= canvas.shape[1] and 0 <= y < y + h <= canvas.shape[0]):
            raise ValueError('Invalid FOCUS crop geometry')

        with torch.inference_mode():
            model_input = np.ascontiguousarray(canvas, dtype=np.float32)
            logits = model(torch.from_numpy(model_input)[None, None])[0]
            if logits.ndim != 3 or logits.shape[0] != 2 or tuple(logits.shape[1:]) != canvas.shape:
                raise ValueError('Unexpected FOCUS segmentation output shape')
            if not torch.isfinite(logits).all():
                raise ValueError('Nonfinite FOCUS output')
            # Preserve the existing independent binary-mask checkpoint contract.
            masks = (logits.sigmoid() >= 0.5).cpu().numpy()

        height, width = pixels.shape
        rows = np.arange(height) * h // height
        columns = np.arange(width) * w // width
        heart, thorax = masks[:, y:y + h, x:x + w][:, rows[:, None], columns]
        if mask_callback is not None:
            mask_callback(heart.copy(), thorax.copy())
        if not heart.any() or not thorax.any():
            return {'status': 'Insufficient segmentation evidence', 'verified': False}

        heart_area = int(np.count_nonzero(heart))
        thorax_area = int(np.count_nonzero(thorax))
        gray = (normalise(original_pixels) * 255).astype(np.uint8)
        overlay = np.repeat(gray[..., None], 3, axis=2)
        overlay[thorax] = (overlay[thorax] * 0.65 + np.array([0, 89, 0])).astype(np.uint8)
        overlay[heart] = (overlay[heart] * 0.65 + np.array([89, 0, 0])).astype(np.uint8)

        png = BytesIO()
        Image.fromarray(overlay).save(png, format='PNG')
        mask_preview = np.zeros((*heart.shape, 3), dtype=np.uint8)
        mask_preview[thorax] = (22, 184, 223)
        mask_preview[heart] = (255, 180, 71)
        overlay_url = 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode()
        outside_fraction = float(np.count_nonzero(heart & ~thorax) / heart_area)
        nested = outside_fraction == 0 and heart_area < thorax_area
        flags = []
        if outside_fraction > 0.01 or heart_area >= thorax_area:
            flags.append('Predicted heart and thorax fail containment or area checks.')
        for mask in (heart, thorax):
            if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
                flags.append('A predicted cardiac or thoracic mask touches the panel edge and may be clipped.')
                break
        return {
            'status': 'Measurement withheld' if flags else 'Research inference complete', 'version': spec['version'],
            'cache_key': focus_cache_key(), 'metrics': focus_metrics(spec_path, spec),
            'checkpoint_sha256': spec.get('sha256'), 'input_shape': [1, 1, *canvas.shape], 'flags': flags,
            'developer_diagnostics': {'cardiac_area_pixels': heart_area, 'thoracic_area_pixels': thorax_area, 'mask_shape': list(heart.shape)},
            'verified': False,
            'overlay': overlay_url,
            'diagnostics': {
                'original_panel': image_data_url(original_pixels),
                'preprocessed_panel': image_data_url((model_input * 255).astype(np.uint8)),
                'predicted_mask': image_data_url(mask_preview, mode='RGB'),
                'overlay': overlay_url,
                'text_cleanup': text_cleanup,
                'preprocessing': f'FOCUS grayscale, {input_size}×{input_size} aspect-preserving letterbox and configured checkpoint normalization',
            },
            'cardiac_area_pixels': heart_area, 'thoracic_area_pixels': thorax_area,
            'cardiothoracic_area_ratio': float(heart_area / thorax_area) if not flags else None,
            'mask_relationship': 'review required' if flags else 'contained' if nested else 'within research tolerance',
            'measurement_units': 'pixel²; no physical calibration available',
            'supported_regions': ['cardiac', 'thoracic'],
        }
    except (ImportError, OSError, ValueError, RuntimeError, KeyError, TypeError,
            AttributeError, IndexError) as exc:
        return failure('focus', exc)


@lru_cache(maxsize=2)
def load_focus(spec_path, _cache_key=None):
    import hashlib
    import torch
    from .segmentation import FocusUNetV2, UNet

    path = Path(spec_path).expanduser()
    spec = json.loads(path.read_text(encoding='utf-8'))
    weights = path.parent / Path(spec['weights']).expanduser()
    with weights.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != spec['sha256']:
            raise ValueError('FOCUS checkpoint checksum mismatch')
    architecture = spec.get('architecture', 'legacy')
    if architecture not in ('legacy', 'focus-v2'):
        raise ValueError('Unsupported FOCUS architecture')
    model = FocusUNetV2() if architecture == 'focus-v2' else UNet(classes=2)
    model.load_state_dict(torch.load(weights, weights_only=True, map_location='cpu'), strict=True)
    return model.eval(), spec
