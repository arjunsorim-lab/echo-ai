"""Research-only DPC-MSGATNet inference with its published channel order."""
from functools import lru_cache
import base64
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

ANATOMICAL_CHANNELS = {
    '0': 'Left ventricle',
    '1': 'Left atrium',
    '2': 'Right ventricle',
    '3': 'Right atrium',
    '4': 'Background',
}
MAPPING_SOURCE = 'DPC-MSGATNet paper, segmentation mask channel order (2023), doi:10.1007/s40747-023-00968-x'
MAX_SINGLE_CHAMBER_FRACTION = 0.80
REVIEWED_CLASS_MAPPING = {
    "Background": 0,
    "Left ventricle": 1,
    "Right ventricle": 2,
    "Left atrium": 3,
    "Right atrium": 4,
}


def chamber_pair_overlay(pixels, labels, anatomical_channels, pair):
    """Render only the two named chamber classes using the model's own mapping."""
    import base64
    from io import BytesIO

    image = np.asarray(Image.fromarray(np.asarray(pixels, dtype=np.uint8)).convert('RGB')).copy()
    label_map = np.asarray(labels)
    if label_map.shape != image.shape[:2] or label_map.ndim != 2:
        raise ValueError('Image and chamber labels must use the same original coordinates')
    if not np.issubdtype(label_map.dtype, np.integer) or not np.isfinite(label_map).all():
        raise ValueError('Expected a finite integer segmentation label map')
    index_to_name = {int(index): str(name) for index, name in anatomical_channels.items()}
    if len(index_to_name) != len(anatomical_channels):
        raise ValueError('Anatomical mapping contains duplicate class IDs')
    pair_names = {
        'ventricular-area': ('Left ventricle', 'Right ventricle'),
        'atrial-area': ('Left atrium', 'Right atrium'),
    }.get(pair)
    if not pair_names:
        raise ValueError('Unsupported chamber comparison pair')
    wanted = {index for index, name in index_to_name.items() if name in pair_names}
    if len(wanted) != 2 or not set(np.unique(label_map)).issubset(set(index_to_name)):
        raise ValueError('Model class mapping does not identify this chamber pair')
    colors = {'Left ventricle': (90, 170, 255), 'Right ventricle': (250, 210, 70),
              'Left atrium': (100, 230, 160), 'Right atrium': (255, 90, 90)}
    for index in wanted:
        mask = label_map == index
        color = np.asarray(colors[index_to_name[index]], dtype=np.float32)
        image[mask] = (image[mask].astype(np.float32) * .45 + color * .55).astype(np.uint8)
    output = BytesIO()
    Image.fromarray(image).save(output, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')


def assess_prediction_quality(labels, background=4):
    """Apply technical mask checks before allowing chamber measurements."""
    labels = np.asarray(labels)
    if labels.ndim != 2 or labels.size == 0 or not np.isfinite(labels).all():
        raise ValueError('Expected a nonempty, finite two-dimensional label map')
    if not np.issubdtype(labels.dtype, np.integer) or not set(np.unique(labels)).issubset(set(range(5))):
        raise ValueError('The label map contains unsupported class IDs')

    counts = np.bincount(labels.ravel(), minlength=5)
    fractions = counts / labels.size
    flags = []
    if np.any(counts == 0):
        flags.append('At least one documented class is empty.')
    foreground_classes = [index for index in range(5) if index != background]
    dominant_class = max(foreground_classes, key=lambda index: fractions[index])
    dominant_fraction = float(fractions[dominant_class])
    if dominant_fraction > MAX_SINGLE_CHAMBER_FRACTION:
        flags.append(
            f"Class {dominant_class} occupies {dominant_fraction:.1%} of the panel; "
            f"this exceeds the {MAX_SINGLE_CHAMBER_FRACTION:.0%} technical mask sanity limit."
        )
    foreground = labels != background
    if foreground[0].any() or foreground[-1].any() or foreground[:, 0].any() or foreground[:, -1].any():
        flags.append('A predicted anatomical mask touches the panel boundary and may be clipped.')
    return {
        'measurements_eligible': not flags,
        'flags': flags,
        'class_fractions': {str(index): float(fractions[index]) for index in range(5)},
        'technical_limit': {'maximum_single_chamber_fraction': MAX_SINGLE_CHAMBER_FRACTION},
    }


def calibrated_class_areas(pixel_counts, pixel_spacing_xy):
    """Convert mask counts to mm² only with valid x/y pixel spacing."""
    spacing = np.asarray(pixel_spacing_xy, dtype=np.float64)
    if spacing.shape != (2,) or not np.isfinite(spacing).all() or np.any(spacing <= 0):
        raise ValueError('Valid positive pixel spacing is required for mm² areas')
    return {
        ANATOMICAL_CHANNELS[str(index)]: float(pixel_counts[str(index)] * spacing[0] * spacing[1])
        for index in range(4)
    }


def same_frame_area_ratios(anatomical_pixel_counts, quality_control):
    """Calculate dimensionless chamber ratios only after mask QC passes."""
    if not quality_control.get('measurements_eligible'):
        return None
    pairs = {
        'LV/RV area ratio': ('Left ventricle', 'Right ventricle'),
        'LA/RA area ratio': ('Left atrium', 'Right atrium'),
    }
    ratios = {}
    for name, (numerator, denominator) in pairs.items():
        values = np.asarray([anatomical_pixel_counts.get(numerator, 0),
                             anatomical_pixel_counts.get(denominator, 0)], dtype=np.float64)
        if not np.isfinite(values).all() or np.any(values <= 0):
            return None
        ratios[name] = float(np.divide(values[0], values[1]))
    return ratios


@lru_cache(maxsize=1)
def load_model(checkpoint_path):
    import torch
    from .dpc_msgatnet.msgatnet import MSGAN

    path = Path(checkpoint_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f'DPC-MSGATNet checkpoint not found: {path}')
    model = MSGAN(img_size=224, imgchan=3)
    weights = torch.load(path, map_location='cpu', weights_only=True)
    model.load_state_dict({key.removeprefix('module.'): value for key, value in weights.items()}, strict=True)
    return model.eval()


def segment_unlabelled(pixels, checkpoint_path, pixel_spacing_xy=None):
    """Return original-coordinate labels and counts in the published channel order."""
    image = np.asarray(pixels)
    if (image.ndim != 2 and not (image.ndim == 3 and image.shape[2] == 3)) or not image.size or not np.isfinite(image).all():
        raise ValueError('A finite grayscale or RGB four-chamber image is required')
    if image.min() < 0 or image.max() > 255:
        raise ValueError('Expected image pixels in the 0–255 range')
    import torch
    from .focus_preprocess import image_data_url, remove_margin_text
    height, width = image.shape[:2]
    original = Image.fromarray(image.astype(np.uint8)).convert('RGB')
    cleaned, text_cleanup = remove_margin_text(np.asarray(original))
    model_image = Image.fromarray(cleaned).convert('RGB')
    resized = model_image.resize((224, 224), Image.Resampling.NEAREST)
    array = np.asarray(resized, dtype=np.float32) / 127.5 - 1.0
    tensor = torch.from_numpy(array.transpose(2, 0, 1).copy()).unsqueeze(0)
    with torch.inference_mode():
        logits = load_model(str(checkpoint_path))(tensor)
        if logits.shape != (1, 5, 224, 224) or not torch.isfinite(logits).all():
            raise ValueError(f'Unexpected DPC-MSGATNet output shape: {tuple(logits.shape)}')
        labels = logits.argmax(dim=1)[0].cpu().numpy().astype(np.uint8)
    restored = np.asarray(Image.fromarray(labels).resize((width, height), Image.Resampling.NEAREST))
    counts = {str(i): int(np.count_nonzero(restored == i)) for i in range(5)}
    mask_colours = np.asarray([
        (255, 90, 90), (90, 170, 255), (250, 210, 70),
        (100, 230, 160), (20, 20, 20),
    ], dtype=np.uint8)
    coloured_mask = mask_colours[restored]
    import os
    mapping_file = os.getenv('ECHO_FETAL_DPC_MAPPING_MANIFEST')
    mapping = ANATOMICAL_CHANNELS
    if mapping_file:
        import json
        from .evaluate_chambers import verify_dpc_class_mapping
        manifest_path = Path(mapping_file).expanduser()
        evidence = json.loads(manifest_path.read_text())
        if not evidence.get('labelled_evidence'):
            raise ValueError('DPC mapping requires documented labelled evidence')
        indices = verify_dpc_class_mapping(Path(checkpoint_path).expanduser(), manifest_path)
        if set(indices.values()) != set(range(5)):
            raise ValueError('DPC mapping must identify each anatomical class exactly once')
        names = {index: name for name, index in REVIEWED_CLASS_MAPPING.items()}
        mapping = {str(index): names[target] for index, target in indices.items()}
    background = next(int(index) for index, name in mapping.items() if name == 'Background')
    quality = assess_prediction_quality(restored, background)
    anatomy_counts = {name: counts[index] for index, name in mapping.items() if name != 'Background'}
    calibrated_areas = None
    if pixel_spacing_xy is not None and quality['measurements_eligible']:
        from .measurements import validated_spacing
        sx, sy = validated_spacing({'mm_per_pixel_xy': pixel_spacing_xy})
        calibrated_areas = {name: count * float(sx * sy) for name, count in anatomy_counts.items()}
    return {'labels': restored, 'output_shape': tuple(logits.shape),
            'channel_pixel_counts': counts,
            'anatomical_channels': mapping,
            'mapping_verified': bool(mapping_file),
            'mapping_locked': bool(mapping_file),
            'background_channel': background,
            'anatomical_pixel_counts': anatomy_counts,
            'area_ratios': same_frame_area_ratios(anatomy_counts, quality),
            'quality_control': quality,
            'calibrated_areas_mm2': calibrated_areas,
            'measurement_status': 'Research candidate' if quality['measurements_eligible'] else 'Measurement withheld',
            'diagnostics': {
                'original_panel': image_data_url(np.asarray(original), mode='RGB'),
                'preprocessed_panel': image_data_url(np.asarray(resized), mode='RGB'),
                'predicted_mask': image_data_url(coloured_mask, mode='RGB'),
                'text_cleanup': text_cleanup,
                'preprocessing': 'DPC-MSGATNet RGB, 224×224 nearest-neighbour resize, channel normalization to [-1,1]',
            },
            'anatomical_masks': ({name: image_data_url((restored == int(index)).astype(np.uint8) * 255)
                                  for index, name in mapping.items() if name != 'Background'}
                                 if mapping_file and quality['measurements_eligible'] else {}),
            'mapping_source': evidence['labelled_evidence'] if mapping_file else MAPPING_SOURCE,
            'status': 'published class order; per-image masks remain unverified'}


def research_overlay(pixels, labels):
    """Colour numbered output classes without assigning anatomical names."""
    import base64
    from io import BytesIO

    image = np.asarray(Image.fromarray(np.asarray(pixels, dtype=np.uint8)).convert('RGB')).copy()
    palette = [(255, 90, 90), (90, 170, 255), (250, 210, 70), (100, 230, 160)]
    for index, colour in enumerate(palette):
        mask = labels == index
        image[mask] = (image[mask] * .5 + np.asarray(colour) * .5).astype(np.uint8)
    output = BytesIO()
    Image.fromarray(image).save(output, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')


def assess_reviewed_prediction_quality(labels):
    """Check the five-class model output without applying the DPC class order."""
    labels = np.asarray(labels)
    if labels.ndim != 2 or not labels.size or not np.isfinite(labels).all():
        raise ValueError('Expected a nonempty finite two-dimensional chamber label map')
    if not np.issubdtype(labels.dtype, np.integer) or not set(np.unique(labels)).issubset(set(range(5))):
        raise ValueError('The chamber model returned unsupported class IDs')
    counts = np.bincount(labels.ravel(), minlength=5)
    flags = []
    if np.any(counts[1:] == 0):
        flags.append('One or more chamber classes are absent from this mask.')
    fractions = counts / labels.size
    if fractions[1:].max(initial=0) > MAX_SINGLE_CHAMBER_FRACTION:
        flags.append('One chamber occupies more than the technical mask sanity limit.')
    foreground = labels != 0
    if foreground[0].any() or foreground[-1].any() or foreground[:, 0].any() or foreground[:, -1].any():
        flags.append('A chamber mask touches the panel boundary and may be clipped.')
    return {
        'measurements_eligible': not flags,
        'flags': flags,
        'class_fractions': {str(index): float(fractions[index]) for index in range(5)},
        'technical_limit': {'maximum_single_chamber_fraction': MAX_SINGLE_CHAMBER_FRACTION},
        'policy': 'reviewed-five-class-unet-v1',
    }


def prepare_reviewed_input(pixels, image_size):
    """Apply the training-time grayscale and aspect-preserving letterbox transform."""
    import torch

    image = np.asarray(pixels)
    if (image.ndim != 2 and not (image.ndim == 3 and image.shape[2] == 3)) or not image.size:
        raise ValueError('A nonempty grayscale or RGB four-chamber image is required')
    if not np.isfinite(image).all() or image.min() < 0 or image.max() > 255:
        raise ValueError('Image pixels must be finite values in the 0–255 range')
    source = Image.fromarray(image.astype(np.uint8)).convert('L')
    source_width, source_height = source.size
    scale = min(image_size / source_width, image_size / source_height)
    width = max(1, round(source_width * scale))
    height = max(1, round(source_height * scale))
    left, top = (image_size - width) // 2, (image_size - height) // 2
    resized = source.resize((width, height), Image.Resampling.BILINEAR)
    canvas = Image.new('L', (image_size, image_size), 0)
    canvas.paste(resized, (left, top))
    array = np.asarray(canvas, dtype=np.float32) / 255.0
    tensor = torch.from_numpy(array[None, None].copy())
    geometry = {'left': left, 'top': top, 'width': width, 'height': height,
                'source_width': source_width, 'source_height': source_height}
    return tensor, source, canvas, geometry


def restore_reviewed_labels(labels, geometry):
    """Crop model padding and nearest-neighbour-resize labels to source coordinates."""
    image_size = np.asarray(labels).shape[0]
    item = geometry
    inner = Image.fromarray(np.asarray(labels, dtype=np.uint8)[
        item['top']:item['top'] + item['height'],
        item['left']:item['left'] + item['width'],
    ])
    restored = inner.resize((item['source_width'], item['source_height']), Image.Resampling.NEAREST)
    if image_size != np.asarray(labels).shape[1]:
        raise ValueError('Model label map must be square')
    return np.asarray(restored, dtype=np.uint8)


@lru_cache(maxsize=2)
def _load_reviewed_model(manifest_path, manifest_digest):
    """Load only an evaluated checkpoint whose class mapping and file hash match."""
    import torch
    from .chamber_annotations import CLASS_MAPPING
    from .segmentation import UNet

    manifest_path = Path(manifest_path)
    raw_manifest = manifest_path.read_bytes()
    if hashlib.sha256(raw_manifest).hexdigest() != manifest_digest:
        raise ValueError('Chamber model manifest changed during loading; retry analysis')
    manifest = json.loads(raw_manifest.decode('utf-8'))
    if manifest.get('architecture') != 'echo-unet5' or manifest.get('class_mapping') != CLASS_MAPPING:
        raise ValueError('Chamber model manifest has an unsupported architecture or class mapping')
    if manifest.get('class_mapping_verified') is not True:
        raise ValueError('Chamber model class mapping has not been verified')
    evaluation = manifest.get('independent_test_evaluation') or {}
    if manifest.get('inference_enabled') is not True or evaluation.get('eligible') is not True:
        raise ValueError('Chamber checkpoint is disabled until independent test evaluation passes')
    evaluation_path = manifest_path.parent / evaluation.get('report', '')
    if (evaluation.get('split') != 'test' or not evaluation_path.is_file()
            or hashlib.sha256(evaluation_path.read_bytes()).hexdigest() != evaluation.get('sha256')):
        raise ValueError('Independent test evaluation report is missing or does not match the model manifest')
    report = json.loads(evaluation_path.read_text(encoding='utf-8'))
    if (report.get('split') != 'test' or report.get('inference_eligible') is not True
            or report.get('class_mapping') != CLASS_MAPPING or int(report.get('patient_count', 0)) < 10):
        raise ValueError('Independent test report does not meet the chamber inference gate')
    from .model_evidence import chamber_protocol_passes, sha256_file
    chambers = [name for name in CLASS_MAPPING if name != 'Background']
    hashes = ('dataset_sha256', 'checkpoint_sha256', 'patient_split_sha256')
    if (any(not manifest.get(key) or manifest[key] != report.get(key) for key in hashes)
            or not chamber_protocol_passes(report.get('acceptance_protocol'), report, chambers)
            or not report.get('paired_comparison_passed', True)):
        raise ValueError('Chamber evaluation provenance or reviewed acceptance protocol did not pass')
    split_path = manifest_path.parent / manifest.get('patient_split_file', '')
    if not split_path.is_file() or sha256_file(split_path) != report['patient_split_sha256']:
        raise ValueError('Chamber patient split file is missing or its checksum does not match')
    checkpoint = manifest_path.parent / manifest.get('checkpoint', '')
    if not checkpoint.is_file() or hashlib.sha256(checkpoint.read_bytes()).hexdigest() != manifest.get('checkpoint_sha256'):
        raise ValueError('Chamber checkpoint is missing or its SHA-256 does not match the manifest')
    device = torch.device('mps' if torch.backends.mps.is_available() else 'cuda' if torch.cuda.is_available() else 'cpu')
    model = UNet(classes=5).to(device)
    weights = torch.load(checkpoint, map_location=device, weights_only=True)
    model.load_state_dict(weights, strict=True)
    model.eval()
    return model, manifest, device


def segment_reviewed_chambers(pixels, manifest_path, pixel_spacing_xy=None):
    """Run the independently evaluated five-class U-Net on a confirmed four-chamber panel."""
    manifest_path = Path(manifest_path).expanduser().resolve()
    raw_manifest = manifest_path.read_bytes()
    manifest_digest = hashlib.sha256(raw_manifest).hexdigest()
    model, manifest, device = _load_reviewed_model(str(manifest_path), manifest_digest)
    import torch
    tensor, source, preprocessed, geometry = prepare_reviewed_input(pixels, int(manifest.get('input_size', 384)))
    with torch.inference_mode():
        logits = model(tensor.to(device))
        expected = (1, 5, int(manifest.get('input_size', 384)), int(manifest.get('input_size', 384)))
        if tuple(logits.shape) != expected or not torch.isfinite(logits).all():
            raise ValueError(f'Unexpected five-class U-Net output shape: {tuple(logits.shape)}')
        model_labels = logits.argmax(dim=1)[0].cpu().numpy().astype(np.uint8)
    labels = restore_reviewed_labels(model_labels, geometry)
    counts = {str(index): int(np.count_nonzero(labels == index)) for index in range(5)}
    names = {str(index): name for name, index in REVIEWED_CLASS_MAPPING.items()}
    anatomy_counts = {names[str(index)]: counts[str(index)] for index in range(1, 5)}
    quality = assess_reviewed_prediction_quality(labels)
    ratios = same_frame_area_ratios(anatomy_counts, quality)
    calibrated = None
    if pixel_spacing_xy is not None and quality['measurements_eligible']:
        spacing = np.asarray(pixel_spacing_xy, dtype=np.float64)
        if spacing.shape != (2,) or not np.isfinite(spacing).all() or np.any(spacing <= 0):
            raise ValueError('Valid positive x/y spacing is required for physical chamber areas')
        calibrated = {name: float(count * spacing[0] * spacing[1]) for name, count in anatomy_counts.items()}

    palette = np.asarray([(12, 12, 12), (238, 89, 89), (80, 145, 245),
                          (242, 190, 66), (67, 175, 126)], dtype=np.uint8)
    source_rgb = np.asarray(source.convert('RGB'), dtype=np.uint8)
    overlay = source_rgb.copy()
    for class_id in range(1, 5):
        mask = labels == class_id
        overlay[mask] = (source_rgb[mask] * 0.45 + palette[class_id] * 0.55).astype(np.uint8)
    from .focus_preprocess import image_data_url
    return {
        'labels': labels,
        'model_name': 'Echo five-class chamber U-Net',
        'output_shape': expected,
        'channel_pixel_counts': counts,
        'anatomical_channels': names,
        'anatomical_pixel_counts': anatomy_counts,
        'area_ratios': ratios,
        'calibrated_areas_mm2': calibrated,
        'quality_control': quality,
        'measurement_status': 'Research candidate' if quality['measurements_eligible'] else 'Measurement withheld',
        'mapping_verified': True,
        'mapping_locked': True,
        'mapping_source': manifest.get('class_mapping_source', 'Reviewed chamber annotation schema'),
        'version': f"Echo chamber U-Net · {manifest.get('checkpoint_sha256', '')[:12]}",
        'status': 'independent test evaluated; per-image masks remain unverified',
        'diagnostics': {
            'original_panel': image_data_url(np.asarray(source.convert('RGB')), mode='RGB'),
            'preprocessed_panel': image_data_url(np.asarray(preprocessed.convert('RGB')), mode='RGB'),
            'predicted_mask': image_data_url(palette[labels], mode='RGB'),
            'overlay': image_data_url(overlay, mode='RGB'),
            'preprocessing': 'Training-matched grayscale float32 [0,1], aspect-preserving letterbox; bilinear image and nearest-neighbour label resize',
        },
        'verified': False,
    }
