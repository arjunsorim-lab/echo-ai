"""Content fingerprints for local research datasets."""
import hashlib
import json
from pathlib import Path

from PIL import Image

from .dataset_validation import pixel_digest


def sha256_file(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def dataset_fingerprint(manifest_path, samples, *, mask_keys=()):
    root = manifest_path.resolve().parent
    digest = hashlib.sha256(manifest_path.read_bytes())
    seen = set()
    for sample in samples:
        paths = []
        for key in ('image', *mask_keys):
            relative = Path(sample[key])
            resolved = (root / relative).resolve()
            if relative.is_absolute() or not resolved.is_relative_to(root):
                raise ValueError('Dataset file must remain inside the dataset directory')
            paths.append(resolved)
        with Image.open(paths[0]) as image:
            image_digest = pixel_digest(image)
        if image_digest in seen:
            raise ValueError('Duplicate source image pixels in dataset')
        seen.add(image_digest)
        digest.update(json.dumps([sha256_file(path) for path in paths]).encode())
    return digest.hexdigest()


def chamber_protocol_passes(protocol, report, chamber_names):
    """Check reviewer-specified thresholds against a held-out report."""
    import math

    if not isinstance(protocol, dict) or not str(protocol.get('reviewer') or '').strip():
        return False
    minimum = protocol.get('minimum_patient_count')
    thresholds = protocol.get('minimum_dice')
    if (not isinstance(minimum, int) or minimum < 10
            or not isinstance(thresholds, dict) or set(thresholds) != set(chamber_names)
            or not protocol.get('dataset_sha256') or protocol['dataset_sha256'] != report.get('dataset_sha256')
            or report.get('split') != 'test' or report.get('patient_count', 0) < minimum):
        return False
    for name in chamber_names:
        threshold = thresholds[name]
        result = report.get('per_class', {}).get(name, {})
        dice = result.get('dice')
        if (type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 < threshold <= 1
                or type(dice) not in (int, float) or not math.isfinite(dice) or not threshold <= dice <= 1):
            return False
    return True
