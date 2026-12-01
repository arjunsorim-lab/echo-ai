"""Dataset admission checks for reviewed research image manifests."""
from collections import defaultdict
import hashlib
from pathlib import Path

import numpy as np
from PIL import Image


def pixel_digest(image):
    pixels = np.asarray(image.convert('L'))
    return hashlib.sha256(str(pixels.shape).encode() + pixels.tobytes()).hexdigest()


def validate_dataset(rows, root, classes=(), *, require_masks=False, require_calibration=False):
    """Return actionable errors. Split checks use confirmed patient IDs."""
    import pandas as pd

    data = pd.DataFrame(rows)
    if data.empty:
        return ['Dataset is empty']
    root = Path(root).resolve()

    def dataset_file(relative):
        path = Path(relative)
        resolved = (root / path).resolve()
        if path.is_absolute() or not resolved.is_relative_to(root):
            raise ValueError('File is outside the dataset')
        return resolved

    errors, hashes = [], defaultdict(list)
    for index, row in enumerate(rows):
        prefix = f'Row {index + 1}'
        try:
            with Image.open(dataset_file(row['image_path'])) as image:
                size, digest = image.size, pixel_digest(image)
        except (KeyError, TypeError, OSError, ValueError):
            errors.append(f'{prefix}: unreadable image')
            continue
        hashes[digest].append(row)
        if require_masks:
            try:
                with Image.open(dataset_file(row['mask_path'])) as mask:
                    if mask.size != size or np.asarray(mask).ndim != 2:
                        errors.append(f'{prefix}: mask geometry does not match image')
            except (KeyError, TypeError, OSError, ValueError):
                errors.append(f'{prefix}: missing or unreadable mask')
        if require_calibration or row.get('spacing_xy_mm') is not None:
            try:
                spacing = np.asarray(row.get('spacing_xy_mm'), dtype=float)
                if (spacing.shape != (2,) or not np.isfinite(spacing).all() or np.any(spacing <= 0)
                        or not row.get('calibration_source')):
                    raise ValueError
            except (TypeError, ValueError):
                errors.append(f'{prefix}: invalid calibration or missing calibration source')
    for group in hashes.values():
        if len(group) > 1:
            errors.append('Duplicate decoded grayscale images')
            if len({row.get('anatomical_view') for row in group}) > 1:
                errors.append('Conflicting labels on duplicate images')
    if 'split' in data:
        if 'patient_group_id' not in data or data['patient_group_id'].fillna('').str.strip().eq('').any():
            errors.append('Missing confirmed patient grouping')
        elif data.groupby('patient_group_id')['split'].nunique().gt(1).any():
            errors.append('Patient leakage across splits')
        if classes:
            for split in ('train', 'validation', 'test'):
                if set(data.loc[data['split'] == split, 'anatomical_view']) != set(classes):
                    errors.append(f'{split}: incomplete class coverage')
    return list(dict.fromkeys(errors))
