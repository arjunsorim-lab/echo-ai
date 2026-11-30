"""Evaluate landmark heatmaps against a held-out patient split."""
import hashlib
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from .landmark_training import LandmarkDataset
from .segmentation import UNet


def evaluate(dataset, model_dir):
    root, output = Path(dataset), Path(model_dir)
    metadata = json.loads((output / 'training.json').read_text())
    names, size = metadata['names'], metadata['size']
    samples = [row for row in metadata['splits'] if row['split'] == 'test']
    if not samples:
        raise ValueError('Held-out patient split is empty')
    inputs = LandmarkDataset(root, samples, names, size)
    model = UNet(classes=len(names))
    model.load_state_dict(torch.load(output / 'landmark-unet.pt', map_location='cpu', weights_only=True), strict=True)
    model.eval()
    errors = {name: [] for name in names}
    with torch.inference_mode():
        for index, sample in enumerate(samples):
            image, _, present = inputs[index]
            logits = model(image.unsqueeze(0))[0].numpy()
            width, height = Image.open(root / sample['image']).size
            scale = min(size / width, size / height)
            w, h = max(1, round(width * scale)), max(1, round(height * scale))
            left, top = (size-w)//2, (size-h)//2
            for channel, name in enumerate(names):
                if not present[channel]:
                    continue
                y, x = np.unravel_index(np.argmax(logits[channel, top:top+h, left:left+w]), (h, w))
                point = np.array([x * width / w, y * height / h])
                errors[name].append(float(np.linalg.norm(point - np.asarray(sample['landmarks'][name]))))
    dataset_file = root / 'dataset.json' if (root / 'dataset.json').exists() else root / 'labels.json'
    dataset_sha256 = hashlib.sha256(dataset_file.read_bytes()).hexdigest() if dataset_file.exists() else None
    report = {'sha256': hashlib.sha256((output / 'landmark-unet.pt').read_bytes()).hexdigest(),
              'dataset_sha256': dataset_sha256,
              'names': names, 'size': size, 'split': 'test', 'unit': 'source pixels', 'research_only': True,
              'patient_count': len({row['patient_group_id'] for row in samples}),
              'per_landmark': {name: {'count': len(values), 'mean_error': float(np.mean(values)) if values else None}
                               for name, values in errors.items()}}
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
