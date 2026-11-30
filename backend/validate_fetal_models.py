"""Independent, local validation for the supplied FOCUS and DPC models.

This script does not train or alter either model. It writes metrics and image
panels under ~/echo-ai-models/model-validation by default.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile

import numpy as np
from PIL import Image, ImageDraw
import torch


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

FOCUS_MD5 = '6dbe819b119b58765e71b83a2d3c871f'
DPC_CLASSES = 5
DPC_CLASS_NAMES = ['Left ventricle', 'Left atrium', 'Right ventricle', 'Right atrium', 'Background']
DPC_MAPPING_SOURCE = 'DPC-MSGATNet paper, five-class mask definition (2023), doi:10.1007/s40747-023-00968-x'
PALETTE = [(230, 70, 70), (70, 150, 235), (245, 190, 50),
           (65, 190, 130), (30, 30, 30)]


def safe_extract_focus(zip_path: Path, destination: Path) -> Path:
    """Extract only held-out images and masks after validating the local ZIP."""
    digest = hashlib.md5(zip_path.read_bytes()).hexdigest()
    if digest != FOCUS_MD5:
        raise ValueError(f'FOCUS ZIP checksum mismatch: {digest}')
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            if not (member.filename.startswith('testing/images/')
                    or member.filename.startswith('testing/annfiles_mask/')):
                continue
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError('Unsafe path in FOCUS ZIP')
            archive.extract(member, destination)
    root = destination
    if not (root / 'testing/images').is_dir():
        raise FileNotFoundError('FOCUS testing/images was not found in the supplied ZIP')
    return root


def load_official_focus_module(script_path: Path):
    """Load the supplied comparison program without requiring its plotting UI."""
    # echo_compare imports pyplot only for saved figures; validation creates its
    # own Pillow composites, so a tiny import stub avoids adding matplotlib.
    if importlib.util.find_spec('matplotlib') is None:
        import types
        matplotlib = types.ModuleType('matplotlib')
        matplotlib.pyplot = types.ModuleType('matplotlib.pyplot')
        sys.modules['matplotlib'] = matplotlib
        sys.modules['matplotlib.pyplot'] = matplotlib.pyplot
    spec = importlib.util.spec_from_file_location('official_echo_compare', script_path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Cannot load supplied FOCUS program: {script_path}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    torch.set_num_threads(min(4, torch.get_num_threads()))
    return module


def binary_metrics(prediction, truth):
    prediction = np.asarray(prediction, dtype=bool)
    truth = np.asarray(truth, dtype=bool)
    if prediction.shape != truth.shape:
        raise ValueError(f'Mask shape mismatch: {prediction.shape} != {truth.shape}')
    intersection = int(np.count_nonzero(prediction & truth))
    pred_count = int(np.count_nonzero(prediction))
    truth_count = int(np.count_nonzero(truth))
    union = pred_count + truth_count - intersection
    dice = 2 * intersection / (pred_count + truth_count) if pred_count + truth_count else 1.0
    iou = intersection / union if union else 1.0
    return {'dice': float(dice), 'iou': float(iou), 'intersection': intersection,
            'predicted_pixels': pred_count, 'ground_truth_pixels': truth_count}


def ratio_percent(heart, thorax):
    heart = np.asarray(heart, dtype=bool)
    thorax = np.asarray(thorax, dtype=bool)
    heart_area = int(np.count_nonzero(heart))
    thorax_area = int(np.count_nonzero(thorax))
    if not 0 < heart_area < thorax_area:
        return None
    return 100.0 * heart_area / thorax_area


def qc_masks(heart, thorax):
    heart = np.asarray(heart, dtype=bool)
    thorax = np.asarray(thorax, dtype=bool)
    flags = []
    if not 0 < heart.sum() < thorax.sum():
        flags.append('empty or non-nested areas')
    outside = np.count_nonzero(heart & ~thorax) / max(1, int(heart.sum()))
    if outside > 0.01:
        flags.append('heart mask extends outside thorax by more than 1%')
    if any(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any()
           for mask in (heart, thorax)):
        flags.append('predicted mask touches panel edge')
    return {'eligible': not flags, 'flags': flags, 'heart_outside_fraction': float(outside)}


def color_mask(mask, color):
    mask = np.asarray(mask, dtype=bool)
    rgb = np.zeros((*mask.shape, 3), dtype=np.uint8)
    rgb[mask] = color
    return Image.fromarray(rgb)


def composite(title, source, ground_truth, prediction, overlay, destination):
    """Save source, GT, prediction and overlay side by side for one case."""
    source = source.convert('RGB')
    items = [
        ('Original image', source),
        ('Ground truth', ground_truth.convert('RGB')),
        ('Predicted mask', prediction.convert('RGB')),
        ('Segmentation overlay', overlay.convert('RGB')),
    ]
    width, height = 300, 300
    sheet = Image.new('RGB', (width * len(items), height + 56), 'white')
    draw = ImageDraw.Draw(sheet)
    draw.text((10, 8), title, fill='black')
    for index, (label, image) in enumerate(items):
        x = index * width
        draw.text((x + 8, 32), label, fill='black')
        image.thumbnail((width - 12, height - 8), Image.Resampling.NEAREST)
        sheet.paste(image, (x + (width - image.width) // 2, height + 48 - image.height))
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination)


def focus_test(root, checkpoint, official, output):
    """Score all held-out FOCUS images and save a four-view image per case."""
    model = official.load_model(str(checkpoint))
    from fetal_ai.focus_comparison import predict as backend_predict
    from fetal_ai.focus_preprocess import remove_margin_text
    image_paths = sorted((root / 'testing/images').glob('*.png'))
    if not image_paths:
        raise FileNotFoundError('No FOCUS testing images were found')
    details = []
    for path in image_paths:
        heart_path = root / 'testing/annfiles_mask' / f'{path.stem}-cardiac.png'
        thorax_path = root / 'testing/annfiles_mask' / f'{path.stem}-thorax.png'
        if not heart_path.is_file() or not thorax_path.is_file():
            raise FileNotFoundError(f'Missing FOCUS masks paired with {path.name}')
        source = Image.open(path).convert('L')
        heart_gt = official.read_mask(heart_path)
        thorax_gt = official.read_mask(thorax_path)
        official_heart, official_thorax = official.predict(model, source)
        cleaned, cleanup = remove_margin_text(np.asarray(source))
        backend_heart, backend_thorax = backend_predict(model, Image.fromarray(cleaned))
        heart_score = binary_metrics(backend_heart, heart_gt)
        thorax_score = binary_metrics(backend_thorax, thorax_gt)
        official_scores = {
            'heart_dice': binary_metrics(official_heart, heart_gt)['dice'],
            'heart_iou': binary_metrics(official_heart, heart_gt)['iou'],
            'thorax_dice': binary_metrics(official_thorax, thorax_gt)['dice'],
            'thorax_iou': binary_metrics(official_thorax, thorax_gt)['iou'],
        }
        gt_ratio = ratio_percent(heart_gt, thorax_gt)
        pred_ratio = ratio_percent(backend_heart, backend_thorax)
        official_ratio = ratio_percent(official_heart, official_thorax)
        qc = qc_masks(backend_heart, backend_thorax)
        official_ratio_error = (abs(official_ratio - gt_ratio)
                                if official_ratio is not None and gt_ratio is not None else None)
        backend_ratio_error = (abs(pred_ratio - gt_ratio)
                               if pred_ratio is not None and gt_ratio is not None else None)

        gt_rgb = np.zeros((*heart_gt.shape, 3), dtype=np.uint8)
        gt_rgb[thorax_gt] = PALETTE[1]
        gt_rgb[heart_gt] = PALETTE[0]
        pred_rgb = np.zeros((*backend_heart.shape, 3), dtype=np.uint8)
        pred_rgb[backend_thorax] = PALETTE[1]
        pred_rgb[backend_heart] = PALETTE[0]
        overlay = np.asarray(source.convert('RGB')).copy()
        for mask, color in ((backend_thorax, PALETTE[1]), (backend_heart, PALETTE[0])):
            edge = mask.copy()
            edge[1:-1, 1:-1] &= ~(
                mask[:-2, 1:-1] & mask[2:, 1:-1]
                & mask[1:-1, :-2] & mask[1:-1, 2:]
            )
            overlay[edge] = color
        composite(f'FOCUS held-out {path.stem}', source,
                  Image.fromarray(gt_rgb), Image.fromarray(pred_rgb),
                  Image.fromarray(overlay), output / 'focus' / f'{path.stem}.png')
        details.append({
            'image_id': path.stem,
            'heart': heart_score,
            'thorax': thorax_score,
            'official_repository_scores_before_app_preprocessing': official_scores,
            'official_ratio_percent': official_ratio,
            'official_ratio_absolute_error_percentage_points': official_ratio_error,
            'backend_ratio_percent': pred_ratio,
            'backend_ratio_absolute_error_percentage_points': backend_ratio_error,
            'official_vs_backend_mask_difference_fraction': {
                'heart': float(np.mean(official_heart != backend_heart)),
                'thorax': float(np.mean(official_thorax != backend_thorax)),
            },
            'text_cleanup': cleanup,
            'ground_truth_ratio_percent': gt_ratio,
            'predicted_ratio_percent': pred_ratio,
            'ratio_absolute_error_percentage_points': backend_ratio_error,
            'quality_check': qc,
            'visualization': f'focus/{path.stem}.png',
        })
    def mean(key, metric):
        values = [row[key][metric] for row in details if row[key][metric] is not None]
        return {'n': len(values), 'mean': float(np.mean(values)) if values else None,
                'sample_sd': float(np.std(values, ddof=1)) if len(values) > 1 else None}
    errors = [row['ratio_absolute_error_percentage_points'] for row in details
              if row['ratio_absolute_error_percentage_points'] is not None]
    official_means = {}
    for metric in ('heart_dice', 'heart_iou', 'thorax_dice', 'thorax_iou'):
        values = [row['official_repository_scores_before_app_preprocessing'][metric] for row in details]
        official_means[metric] = float(np.mean(values))
    official_ratio_errors = [row['official_ratio_absolute_error_percentage_points'] for row in details
                             if row['official_ratio_absolute_error_percentage_points'] is not None]
    return {
        'checkpoint': str(checkpoint),
        'checkpoint_sha256': hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        'split': 'FOCUS testing', 'images': len(details),
        'heart_dice': mean('heart', 'dice'), 'heart_iou': mean('heart', 'iou'),
        'thorax_dice': mean('thorax', 'dice'), 'thorax_iou': mean('thorax', 'iou'),
        'official_repository_raw_input_mean': official_means,
        'official_repository_raw_input_ratio_error_percentage_points': {
            'n': len(official_ratio_errors),
            'mae': float(np.mean(official_ratio_errors)) if official_ratio_errors else None,
            'sample_sd': float(np.std(official_ratio_errors, ddof=1)) if len(official_ratio_errors) > 1 else None,
        },
        'ratio_error_percentage_points': {
            'n': len(errors), 'mae': float(np.mean(errors)) if errors else None,
            'sample_sd': float(np.std(errors, ddof=1)) if len(errors) > 1 else None,
        },
        'per_image': details,
    }


def official_dpc_tensor(pixels):
    """Reproduce author test.py JointTransform2D RGB validation transform."""
    image = Image.fromarray(np.asarray(pixels, dtype=np.uint8)).convert('RGB')
    image = image.resize((224, 224), Image.Resampling.NEAREST)
    array = np.asarray(image, dtype=np.float32).transpose(2, 0, 1) / 255.0
    return torch.from_numpy(((array - 0.5) / 0.5).copy()).unsqueeze(0)


def tensor_preview(tensor, output):
    rgb = tensor[0].detach().cpu().numpy().transpose(1, 2, 0)
    rgb = np.clip((rgb + 1.0) * 127.5, 0, 255).astype(np.uint8)
    output.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgb).save(output)


def overlay_labels(image, labels):
    source = Image.fromarray(np.asarray(image, dtype=np.uint8)).convert('RGB')
    labels = np.asarray(labels)
    rgb = np.asarray(source).copy()
    for class_id in range(DPC_CLASSES - 1):
        mask = labels == class_id
        rgb[mask] = (0.45 * rgb[mask] + 0.55 * np.asarray(PALETTE[class_id])).astype(np.uint8)
    return Image.fromarray(rgb)


def dpc_inference(model, pixels, *, clean):
    from fetal_ai.focus_preprocess import remove_margin_text
    source = np.asarray(pixels, dtype=np.uint8)
    cleanup = {'removed_pixels': 0, 'regions': []}
    if clean:
        gray, cleanup = remove_margin_text(source)
        prepared = np.asarray(Image.fromarray(gray).convert('RGB'))
    else:
        prepared = np.asarray(Image.fromarray(source).convert('RGB'))
    tensor = official_dpc_tensor(prepared)
    with torch.inference_mode():
        logits = model(tensor)
        if logits.shape != (1, DPC_CLASSES, 224, 224) or not torch.isfinite(logits).all():
            raise ValueError(f'Unexpected DPC output tensor: {tuple(logits.shape)}')
        # The official test applies softmax then argmax; argmax(logits) is equivalent.
        official_labels = torch.softmax(logits, dim=1).argmax(dim=1)[0].cpu().numpy().astype(np.uint8)
        backend_labels = logits.argmax(dim=1)[0].cpu().numpy().astype(np.uint8)
    labels = np.asarray(Image.fromarray(backend_labels).resize(
        (source.shape[1], source.shape[0]), Image.Resampling.NEAREST))
    return tensor, labels, official_labels, cleanup, backend_labels


def find_dpc_label(sample, label_root):
    if not label_root:
        return None
    matches = [path for path in label_root.rglob('*') if path.is_file()
               and path.stem.lower() == sample.stem.lower()]
    return matches[0] if len(matches) == 1 else None


def score_dpc_labels(prediction, label_path):
    if not label_path:
        return {'available': False, 'reason': 'No unique paired author ground-truth mask was found.'}
    mask_image = Image.open(label_path)
    truth = np.asarray(mask_image)
    if truth.ndim != 2:
        return {'available': False, 'reason': f'Paired label is {truth.ndim}-D/color encoded; numeric class IDs are not established.'}
    ids = np.unique(truth)
    if not set(map(int, ids)).issubset(set(range(DPC_CLASSES))):
        return {'available': False, 'reason': f'Ground-truth values are not IDs 0–4: {ids.tolist()}'}
    truth = truth.astype(np.uint8)
    if truth.shape != prediction.shape:
        truth = np.asarray(Image.fromarray(truth).resize(
            (prediction.shape[1], prediction.shape[0]), Image.Resampling.NEAREST))
    return {
        'available': True,
        'label_file': str(label_path),
        'ground_truth_ids': list(map(int, ids)),
        'class_names_by_id': {str(index): DPC_CLASS_NAMES[index] for index in range(DPC_CLASSES)},
        'background_id': 4,
        'class_mapping_source': DPC_MAPPING_SOURCE,
        'per_class': {
            str(class_id): binary_metrics(prediction == class_id, truth == class_id)
            for class_id in range(DPC_CLASSES)
        },
    }


def dpc_samples(test_dir, label_dir, checkpoint, output):
    from fetal_ai.chamber_segmentation import load_model, segment_unlabelled
    model = load_model(str(checkpoint)).cpu().eval()
    files = sorted(path for path in test_dir.rglob('*')
                   if path.suffix.lower() in {'.png', '.jpg', '.jpeg', '.bmp'}) if test_dir.exists() else []
    results = []
    for sample in files:
        image = Image.open(sample).convert('RGB')
        raw_tensor, raw_labels, raw_official, _, raw_backend = dpc_inference(model, np.asarray(image), clean=False)
        cleaned_tensor, clean_labels, clean_official, cleanup, clean_backend = dpc_inference(model, np.asarray(image), clean=True)
        actual_backend = segment_unlabelled(np.asarray(image), str(checkpoint))
        actual_backend_labels = actual_backend['labels']
        label_path = find_dpc_label(sample, label_dir)
        result = {
            'sample': sample.name,
            'original_image_mode': Image.open(sample).mode,
            'original_image_size': list(image.size),
            'input_shape': list(raw_tensor.shape),
            'rgb': True,
            'normalization': 'ToTensor RGB then Normalize(mean=[0.5]*3, std=[0.5]*3)',
            'resize': '224×224 nearest-neighbour square resize (official test.py)',
            'checkpoint_load': 'strict state_dict load via Echo AI model loader',
            'official_softmax_argmax_equals_backend_logits_argmax': bool(np.array_equal(raw_official, raw_backend)),
            'backend_clean_path_output_matches_same_tensor_logits_argmax': bool(np.array_equal(clean_official, clean_backend)),
            'echo_ai_backend_labels_match_validation_clean_path': bool(np.array_equal(actual_backend_labels, clean_labels)),
            'echo_ai_backend_cleaned_class_pixel_counts': actual_backend['channel_pixel_counts'],
            'raw_vs_cleaned_different_source_pixels_fraction': float(np.mean(raw_labels != clean_labels)),
            'cleanup': cleanup,
            'predicted_class_pixel_counts': {
                str(index): int(np.count_nonzero(clean_labels == index)) for index in range(DPC_CLASSES)
            },
            'ground_truth': score_dpc_labels(clean_labels, label_path),
        }
        name = sample.stem
        tensor_preview(cleaned_tensor, output / 'dpc' / f'{name}-model-tensor.png')
        Image.fromarray(clean_labels).save(output / 'dpc' / f'{name}-predicted-mask.png')
        overlay_labels(image, clean_labels).save(output / 'dpc' / f'{name}-overlay.png')
        result['artifacts'] = {
            'model_tensor_preview': f'dpc/{name}-model-tensor.png',
            'predicted_mask': f'dpc/{name}-predicted-mask.png',
            'overlay': f'dpc/{name}-overlay.png',
        }
        results.append(result)
    return {
        'checkpoint': str(checkpoint),
        'checkpoint_sha256': hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        'samples_found': len(files),
        'class_mapping': {str(index): name for index, name in enumerate(DPC_CLASS_NAMES)},
        'class_mapping_source': DPC_MAPPING_SOURCE,
        'ground_truth_mask_validation': {
            'available': any(result['ground_truth']['available'] for result in results),
            'reason': None if any(result['ground_truth']['available'] for result in results)
            else 'Author-provided test files are image-only; there are no paired labelled masks to evaluate against.',
        },
        'samples': results,
    }


def uploaded_image(image_path, panel_bounds, focus_bundle, dpc_checkpoint, output):
    from fetal_ai.focus_preprocess import remove_margin_text
    from fetal_ai.focus_comparison import load_model as load_focus_model, predict as focus_predict, canvas as focus_canvas
    from fetal_ai.chamber_segmentation import load_model as load_dpc_model

    image = Image.open(image_path).convert('RGB')
    x, y, width, height = panel_bounds
    if min(x, y) < 0 or min(width, height) < 1 or x + width > image.width or y + height > image.height:
        raise ValueError(f'Panel bounds are outside the upload: {panel_bounds}')
    panel = np.asarray(image.crop((x, y, x + width, y + height)))
    cleaned_gray, cleanup = remove_margin_text(np.asarray(Image.fromarray(panel).convert('L')))
    cleaned_rgb = np.asarray(Image.fromarray(cleaned_gray).convert('RGB'))
    focus_model = load_focus_model(str(focus_bundle / 'focus_model.pt'))
    dpc_model = load_dpc_model(str(dpc_checkpoint)).cpu().eval()
    focus_raw = focus_predict(focus_model, Image.fromarray(panel).convert('L'))
    focus_clean = focus_predict(focus_model, Image.fromarray(cleaned_gray))
    focus_model_input, _ = focus_canvas(Image.fromarray(cleaned_gray))
    focus_results = {}
    for label, masks in [('raw_extracted_panel', focus_raw), ('text_suppressed_same_bounds', focus_clean)]:
        heart, thorax = masks
        focus_results[label] = {
            'heart_dice_vs_other_input': None,
            'heart_pixels': int(np.count_nonzero(heart)),
            'thorax_pixels': int(np.count_nonzero(thorax)),
            'ratio_percent': ratio_percent(heart, thorax),
            'quality_check': qc_masks(heart, thorax),
        }
    focus_results['cross_input_mask_difference_fraction'] = {
        'heart': float(np.mean(focus_raw[0] != focus_clean[0])),
        'thorax': float(np.mean(focus_raw[1] != focus_clean[1])),
    }

    dpc_raw_tensor, dpc_raw, dpc_raw_official, _, dpc_raw_backend = dpc_inference(dpc_model, panel, clean=False)
    dpc_clean_tensor, dpc_clean, dpc_clean_official, _, dpc_clean_backend = dpc_inference(dpc_model, panel, clean=True)
    from fetal_ai.chamber_segmentation import segment_unlabelled
    actual_backend = segment_unlabelled(panel, str(dpc_checkpoint))
    actual_backend_labels = actual_backend['labels']
    dpc_counts = {str(i): int(np.count_nonzero(dpc_clean == i)) for i in range(DPC_CLASSES)}
    from fetal_ai.chamber_segmentation import assess_prediction_quality
    dpc_results = {
        'output_shape': [1, DPC_CLASSES, 224, 224],
        'input_shape': list(dpc_clean_tensor.shape),
        'input_resize': '224×224 square, nearest neighbour; original panel coordinates retained for mask restoration',
        'rgb_channels': 3,
        'normalization': 'RGB ToTensor followed by channel-wise (x - 0.5) / 0.5, range [-1,1]',
        'tensor_min': float(dpc_clean_tensor.min()),
        'tensor_max': float(dpc_clean_tensor.max()),
        'tensor_channel_means': [float(value) for value in dpc_clean_tensor[0].mean(dim=(1, 2))],
        'checkpoint_sha256': hashlib.sha256(dpc_checkpoint.read_bytes()).hexdigest(),
        'raw_class_pixel_counts': {str(i): int(np.count_nonzero(dpc_raw == i)) for i in range(DPC_CLASSES)},
        'cleaned_class_pixel_counts': dpc_counts,
        'raw_vs_cleaned_changed_pixel_fraction': float(np.mean(dpc_raw != dpc_clean)),
        'actual_backend_labels_match_validation_clean_path': bool(np.array_equal(actual_backend_labels, dpc_clean)),
        'actual_backend_vs_official_labels_different_pixel_fraction': float(np.mean(actual_backend_labels != dpc_raw)),
        'actual_backend_class_pixel_counts': actual_backend['channel_pixel_counts'],
        'official_softmax_argmax_equals_backend_logits_argmax': bool(np.array_equal(dpc_clean_official, dpc_clean_backend)),
        'raw_official_transform_matches_backend_logits_argmax': bool(np.array_equal(dpc_raw_official, dpc_raw_backend)),
        'quality_check_raw': assess_prediction_quality(dpc_raw),
        'quality_check_cleaned': assess_prediction_quality(dpc_clean),
        'quality_check_actual_backend': actual_backend['quality_control'],
    }

    folder = output / 'uploaded-image'
    folder.mkdir(parents=True, exist_ok=True)
    Image.fromarray(panel).save(folder / 'original-extracted-panel.png')
    Image.fromarray(cleaned_rgb).save(folder / 'text-suppressed-same-bounds.png')
    Image.fromarray((focus_model_input * 255).astype(np.uint8)).save(folder / 'focus-model-tensor-preview.png')
    tensor_preview(official_dpc_tensor(cleaned_rgb), folder / 'dpc-model-tensor-preview.png')
    Image.fromarray(dpc_clean).save(folder / 'dpc-predicted-mask.png')
    overlay_labels(panel, dpc_clean).save(folder / 'dpc-overlay.png')
    for tag, masks in [('raw', focus_raw), ('cleaned', focus_clean)]:
        heart, thorax = masks
        mask_rgb = np.zeros((*heart.shape, 3), dtype=np.uint8)
        mask_rgb[thorax] = PALETTE[1]
        mask_rgb[heart] = PALETTE[0]
        Image.fromarray(mask_rgb).save(folder / f'focus-{tag}-predicted-mask.png')
        overlay = np.asarray(Image.fromarray(panel).convert('RGB')).copy()
        for mask, color in ((thorax, PALETTE[1]), (heart, PALETTE[0])):
            overlay[mask] = (0.5 * overlay[mask] + 0.5 * np.asarray(color)).astype(np.uint8)
        Image.fromarray(overlay).save(folder / f'focus-{tag}-overlay.png')
    dpc_results['artifacts'] = {
        'original_panel': 'uploaded-image/original-extracted-panel.png',
        'text_suppressed_same_bounds': 'uploaded-image/text-suppressed-same-bounds.png',
        'focus_model_tensor_preview': 'uploaded-image/focus-model-tensor-preview.png',
        'dpc_model_tensor_preview': 'uploaded-image/dpc-model-tensor-preview.png',
        'dpc_mask': 'uploaded-image/dpc-predicted-mask.png',
        'dpc_overlay': 'uploaded-image/dpc-overlay.png',
    }
    return {
        'image': str(image_path), 'panel_bounds_xywh': list(panel_bounds),
        'text_cleanup': cleanup, 'focus': focus_results, 'dpc': dpc_results,
    }


def extract_selected_panel(image_path, panel_id):
    """Use Echo AI's montage layout detector and return source-coordinate bounds."""
    from fetal_ai.montage import detect_grid_regions, detect_regions
    image = Image.open(image_path).convert('L')
    pixels = np.asarray(image)
    boxes = detect_grid_regions(pixels) or detect_regions(pixels)
    if panel_id < 1 or panel_id > len(boxes):
        raise ValueError(f'Panel {panel_id} is outside the extracted {len(boxes)} regions')
    bounds = tuple(map(int, boxes[panel_id - 1]))
    return image, bounds


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--focus-zip', type=Path, default=Path.home() / 'echo-ai-models/FOCUS-dataset.zip')
    parser.add_argument('--focus-bundle', type=Path, default=Path.home() / 'Downloads/Echo_AI_FOCUS')
    parser.add_argument('--focus-script', type=Path, default=Path.home() / 'Downloads/Echo_AI_FOCUS/echo_compare.py')
    parser.add_argument('--dpc-checkpoint', type=Path, default=Path.home() / 'echo-ai-models/dpc-msgatnet/author-checkpoint.pth')
    parser.add_argument('--dpc-test-dir', type=Path, default=Path('/tmp/dpc-msgatnet-author-samples'))
    parser.add_argument('--dpc-label-dir', type=Path)
    parser.add_argument('--image', type=Path, default=REPO / 'backend/uploads/fetal_echo_image.jpeg')
    parser.add_argument('--panel-id', type=int, default=2,
                        help='Panel ID selected from this supplied nine-panel test montage (default: 2)')
    parser.add_argument('--output', type=Path, default=Path.home() / 'echo-ai-models/model-validation')
    parser.add_argument('--skip-focus', action='store_true',
                        help='Reuse the existing FOCUS metrics in output/validation-report.json; rerun DPC and uploaded image only.')
    return parser.parse_args()


def main():
    args = parse_args()
    for required in (args.focus_zip, args.focus_bundle / 'focus_model.pt', args.focus_script,
                     args.dpc_checkpoint, args.image):
        if not required.is_file():
            raise FileNotFoundError(required)
    args.output.mkdir(parents=True, exist_ok=True)
    report_path = args.output / 'validation-report.json'
    if args.skip_focus:
        if not report_path.is_file():
            raise FileNotFoundError('--skip-focus needs a prior output/validation-report.json')
        focus_report = json.loads(report_path.read_text())['focus']
        official_errors = [
            abs(row['official_ratio_percent'] - row['ground_truth_ratio_percent'])
            for row in focus_report['per_image']
            if row['official_ratio_percent'] is not None and row['ground_truth_ratio_percent'] is not None
        ]
        focus_report['official_repository_raw_input_ratio_error_percentage_points'] = {
            'n': len(official_errors),
            'mae': float(np.mean(official_errors)) if official_errors else None,
            'sample_sd': float(np.std(official_errors, ddof=1)) if len(official_errors) > 1 else None,
        }
    else:
        official_focus = load_official_focus_module(args.focus_script)
        with tempfile.TemporaryDirectory(prefix='echo-focus-validation-') as temporary:
            root = safe_extract_focus(args.focus_zip, Path(temporary))
            focus_report = focus_test(root, args.focus_bundle / 'focus_model.pt', official_focus, args.output)
    dpc_report = dpc_samples(args.dpc_test_dir, args.dpc_label_dir, args.dpc_checkpoint, args.output)
    upload_image, bounds = extract_selected_panel(args.image, args.panel_id)
    # The non-clipping anatomy-only alternative suppresses OCR on the original
    # panel bounds. It does not crop away pixels, since anatomy extent is unknown.
    upload_report = uploaded_image(args.image, bounds, args.focus_bundle,
                                   args.dpc_checkpoint, args.output)
    report = {
        'validation_script': str(Path(__file__).resolve()),
        'focus': focus_report,
        'dpc_author_samples': dpc_report,
        'uploaded_image': upload_report,
        'limitations': [
            'Model evaluation metrics do not establish clinical validity.',
            'DPC per-class Dice/IoU require paired author ground-truth masks with documented class IDs.',
            'The uploaded JPEG has no calibrated spatial metadata; no physical measurements are produced.',
        ],
    }
    report_path.write_text(json.dumps(report, indent=2))
    print(json.dumps({
        'report': str(report_path),
        'focus': {key: focus_report[key] for key in ('images', 'heart_dice', 'heart_iou', 'thorax_dice', 'thorax_iou', 'ratio_error_percentage_points')},
        'dpc_samples': dpc_report['samples_found'],
        'dpc_ground_truth_masks_available': any(sample['ground_truth']['available'] for sample in dpc_report['samples']),
        'uploaded_panel_bounds': upload_report['panel_bounds_xywh'],
        'uploaded_dpc_raw_vs_clean_changed_fraction': upload_report['dpc']['raw_vs_cleaned_changed_pixel_fraction'],
    }, indent=2), flush=True)


if __name__ == '__main__':
    main()
