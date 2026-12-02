"""Audit published FOCUS reference masks or evaluate independent reviewed images."""
import argparse
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image

from .dataset_validation import pixel_digest
from .image_processing import load_image
from .inference import focus_cache_key, focus_segmentation
from .model_evidence import dataset_fingerprint

FOCUS_MD5 = '6dbe819b119b58765e71b83a2d3c871f'


def open_archive(path):
    with Path(path).open('rb') as stream:
        if hashlib.file_digest(stream, 'md5').hexdigest() != FOCUS_MD5:
            raise ValueError('FOCUS archive does not match the official checksum')
    return ZipFile(path)


def mask_from(source):
    with Image.open(source) as image:
        return np.asarray(image.convert('L')) != 0


def focus_reference_audit(path):
    result = {}
    with open_archive(path) as archive:
        for split in ('training', 'validation', 'testing'):
            ratios = []
            prefix = f'{split}/annfiles_mask/'
            for name in archive.namelist():
                if name.startswith(prefix) and name.endswith('-cardiac.png'):
                    heart = mask_from(BytesIO(archive.read(name)))
                    thorax = mask_from(BytesIO(archive.read(name.replace('-cardiac.png', '-thorax.png'))))
                    if heart.shape != thorax.shape or not 0 < heart.sum() < thorax.sum():
                        raise ValueError(f'Invalid reference masks for {name}')
                    ratios.append(np.count_nonzero(heart) / np.count_nonzero(thorax))
            if not ratios:
                raise ValueError(f'No reference masks for {split}')
            result[split] = {'count': len(ratios), 'mean_ratio_percent': float(np.mean(ratios) * 100)}
    return {'kind': 'Published reference mask statistics', 'archive_md5': FOCUS_MD5, 'splits': result}


def reject_overlap(samples, root, archive_path):
    with open_archive(archive_path) as archive:
        hashes = set()
        for name in archive.namelist():
            if '/images/' in name and name.lower().endswith(('.png', '.jpg', '.jpeg')):
                with Image.open(BytesIO(archive.read(name))) as image:
                    hashes.add(pixel_digest(image))
    if not hashes:
        raise ValueError('No original FOCUS images were available for overlap checking')
    for sample in samples:
        with Image.open(root / sample['image']) as image:
            if pixel_digest(image) in hashes:
                raise ValueError('Exact source image overlap with original FOCUS dataset')


def mask_scores(prediction, truth):
    intersection = np.count_nonzero(prediction & truth)
    return (2 * intersection / (prediction.sum() + truth.sum()),
            intersection / np.count_nonzero(prediction | truth))


def evaluate(manifest, archive_path):
    manifest = Path(manifest)
    spec = json.loads(manifest.read_text())
    root = manifest.parent
    required = ('dataset', 'source_url', 'usage_permission', 'independence_documentation', 'independence_reviewer')
    if any(not spec.get(key) for key in required):
        raise ValueError('External dataset requires authorised provenance and reviewed patient-independence documentation')
    samples = spec['samples']
    if not samples or any(not row.get('patient_group_id') or not row.get('reviewer')
                          or row.get('review_status') != 'approved' for row in samples):
        raise ValueError('Each independent sample needs approved reference masks and patient grouping')
    digest = dataset_fingerprint(manifest, samples, mask_keys=('heart_mask', 'thorax_mask'))
    reject_overlap(samples, root, archive_path)
    checkpoint_key = focus_cache_key()
    if not checkpoint_key:
        raise ValueError('No matching active FOCUS checkpoint')
    active = json.loads(Path(os.environ['ECHO_FETAL_FOCUS_MANIFEST']).expanduser().read_text())

    evidence = []
    for sample in samples:
        pixels, _ = load_image(str(root / sample['image']))
        heart, thorax = (mask_from(root / sample[key]) for key in ('heart_mask', 'thorax_mask'))
        if (heart.shape != pixels.shape or thorax.shape != pixels.shape
                or not 0 < heart.sum() < thorax.sum() or np.any(heart & ~thorax)):
            raise ValueError('Invalid reference geometry or containment')
        evidence.append((pixels, heart, thorax))

    overlap_scores, ratio_errors, cases = [], [], []
    for index, (pixels, heart, thorax) in enumerate(evidence):
        masks = []
        result = focus_segmentation(pixels, mask_callback=lambda h, t: masks.append((h, t)))
        ratio = result.get('cardiothoracic_area_ratio')
        state = 'failed' if not masks else 'withheld' if ratio is None else 'valid'
        cases.append({'sample': index + 1, 'state': state, 'status': result.get('status'),
                      'flags': result.get('flags', [])})
        if masks:
            predicted_heart, predicted_thorax = masks[0]
            overlap_scores.append((*mask_scores(predicted_heart, heart), *mask_scores(predicted_thorax, thorax)))
            if state == 'valid':
                ratio_errors.append(abs(np.count_nonzero(predicted_heart) / np.count_nonzero(predicted_thorax)
                                        - np.count_nonzero(heart) / np.count_nonzero(thorax)))
    if focus_cache_key() != checkpoint_key:
        raise ValueError('Active FOCUS checkpoint changed during evaluation')
    return {
        'dataset_provenance': {key: spec[key] for key in required},
        'dataset_sha256': digest, 'checkpoint_sha256': active['sha256'],
        'patient_count': len({row['patient_group_id'] for row in samples}),
        'attempted': len(samples), 'valid': len(ratio_errors),
        'failed': sum(case['state'] == 'failed' for case in cases),
        'withheld': sum(case['state'] == 'withheld' for case in cases),
        'coverage': len(ratio_errors) / len(samples), 'cases': cases,
        'mask_overlap_count': len(overlap_scores),
        'mask_overlap_means': dict(zip(('heart_dice', 'heart_iou', 'thorax_dice', 'thorax_iou'),
                                       np.mean(overlap_scores, axis=0).tolist())) if overlap_scores else None,
        'ratio_mae': float(np.mean(ratio_errors)) if ratio_errors else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--focus-archive', type=Path, required=True)
    parser.add_argument('--dataset-manifest', type=Path)
    args = parser.parse_args()
    result = evaluate(args.dataset_manifest, args.focus_archive) if args.dataset_manifest else focus_reference_audit(args.focus_archive)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
