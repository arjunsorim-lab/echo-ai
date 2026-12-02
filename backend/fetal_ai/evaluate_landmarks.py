"""Evaluate landmark heatmaps against a held-out patient split."""
from collections import defaultdict
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from .landmark_training import LandmarkDataset
from .segmentation import UNet
from .chamber_training import split_by_patient
from .landmark_inference import decode_landmarks
from .model_evidence import dataset_fingerprint, sha256_file


def evaluate(dataset, model_dir):
    root, output = Path(dataset), Path(model_dir)
    metadata = json.loads((output / 'training.json').read_text())
    names, size = metadata['names'], metadata['size']
    manifest = root / 'dataset.json'
    data = json.loads(manifest.read_text())
    dataset_hash = dataset_fingerprint(manifest, data['samples'])
    checkpoint_hash = sha256_file(output / 'landmark-unet.pt')
    if (dataset_hash != metadata.get('dataset_sha256') or checkpoint_hash != metadata.get('sha256')
            or names != data.get('landmark_names') or split_by_patient(data['samples']) != metadata['splits']):
        raise ValueError('Landmark training dataset, checkpoint or patient split does not match')
    samples = [row for row in metadata['splits'] if row['split'] == 'test']
    if not samples:
        raise ValueError('Held-out patient split is empty')
    inputs = LandmarkDataset(root, samples, names, size)
    model = UNet(classes=len(names))
    model.load_state_dict(torch.load(output / 'landmark-unet.pt', map_location='cpu', weights_only=True), strict=True)
    model.eval()
    observations = defaultdict(list)
    with torch.inference_mode():
        for index, sample in enumerate(samples):
            image, _, present = inputs[index]
            logits = model(image.unsqueeze(0))[0].numpy()
            with Image.open(root / sample['image']) as source:
                width, height = source.size
            scale = min(size / width, size / height)
            w, h = max(1, round(width * scale)), max(1, round(height * scale))
            bounds = ((size-w)//2, (size-h)//2, w, h)
            patient = sample['patient_group_id']
            truth = sample['landmarks']
            for channel, name in enumerate(names):
                if present[channel]:
                    error = None
                    try:
                        point, = decode_landmarks(logits, names, [name], bounds, (width, height))
                        error = float(np.linalg.norm(np.asarray(point) - truth[name]))
                    except ValueError:
                        pass
                    observations[(name, 'source pixels')].append((patient, error))
            for name in names:
                if not name.endswith('/endpoint-1'):
                    continue
                metric = name.removesuffix('/endpoint-1')
                axis = metric.endswith('/Cardiac axis angle')
                keys = [f'{metric}/endpoint-{i}' for i in range(1, 4 if axis else 3)]
                if not all(truth.get(key) is not None for key in keys):
                    continue
                spacing = sample.get('spacing_xy_mm')
                unit = 'degrees' if axis else 'mm' if spacing is not None else 'pixels'
                error = None
                try:
                    from .measurements import cardiac_axis_degrees, validated_spacing
                    if axis or spacing is not None:
                        spacing = validated_spacing({'mm_per_pixel_xy': spacing})
                    else:
                        spacing = np.ones(2)
                    predicted = decode_landmarks(logits, names, keys, bounds, (width, height))
                    expected = [truth[key] for key in keys]
                    def measure(points):
                        delta = (np.asarray(points[1:]) - points[0]) * spacing
                        return abs(cardiac_axis_degrees(*(delta * [1, -1]))) if axis else np.linalg.norm(delta[0])
                    error = float(abs(measure(predicted) - measure(expected)))
                except (ValueError, TypeError):
                    pass
                observations[(metric, unit)].append((patient, error))

    def summary(values, unit):
        valid = [(patient, value) for patient, value in values if value is not None and np.isfinite(value)]
        mean = float(np.mean([value for _, value in valid])) if valid else None
        return {'attempted': len(values), 'valid': len(valid), 'failed': len(values) - len(valid),
                'coverage': len(valid) / len(values) if values else 0,
                'patient_count': len({patient for patient, _ in values}),
                'valid_patient_count': len({patient for patient, _ in valid}),
                'count': len(valid), 'mae': mean, 'mean_error': mean, 'unit': unit}

    per_measurement = {}
    for (metric, unit), values in observations.items():
        if unit != 'source pixels':
            per_measurement.setdefault(metric, {})[unit] = summary(values, unit)
    report = {'sha256': checkpoint_hash, 'dataset_sha256': dataset_hash,
              'names': names, 'size': size, 'split': 'test', 'research_only': True,
              'patient_count': len({row['patient_group_id'] for row in samples}),
              'per_measurement': per_measurement,
              'per_landmark': {name: summary(observations[(name, 'source pixels')], 'source pixels')
                               for name in names}}
    (output / 'landmark-evaluation.json').write_text(json.dumps(report, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', required=True)
    parser.add_argument('--model', required=True)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.dataset, args.model), indent=2))


if __name__ == '__main__':
    main()
