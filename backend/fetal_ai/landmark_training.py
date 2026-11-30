"""Train research landmark heatmaps from reviewed, patient-grouped annotations."""
import hashlib
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torch.utils.data import Dataset, DataLoader

from .chamber_training import split_by_patient
from .segmentation import UNet


class LandmarkDataset(Dataset):
    """Load reviewer-approved image coordinates as Gaussian target heatmaps."""
    def __init__(self, root, samples, names, size=256):
        self.root, self.samples, self.names, self.size = Path(root), samples, names, size

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        sample = self.samples[index]
        if sample.get('review_status') != 'approved' or not sample.get('reviewer'):
            raise ValueError('Each landmark annotation requires an authorised review')
        relative = Path(sample['image'])
        path = (self.root / relative).resolve()
        if relative.is_absolute() or '..' in relative.parts or self.root.resolve() not in path.parents:
            raise ValueError('Image path must remain inside the dataset')
        image = Image.open(path).convert('L')
        width, height = image.size
        scale = min(self.size / width, self.size / height)
        w, h = max(1, round(width * scale)), max(1, round(height * scale))
        left, top = (self.size - w) // 2, (self.size - h) // 2
        canvas = np.zeros((self.size, self.size), dtype=np.float32)
        canvas[top:top+h, left:left+w] = np.asarray(image.resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32) / 255
        yy, xx = np.mgrid[:self.size, :self.size]
        targets = np.zeros((len(self.names), self.size, self.size), dtype=np.float32)
        present = np.zeros(len(self.names), dtype=np.float32)
        for i, name in enumerate(self.names):
            point = sample.get('landmarks', {}).get(name)
            if point is None:
                continue
            x, y = map(float, point)
            if not np.isfinite([x, y]).all() or not (0 <= x < width and 0 <= y < height):
                raise ValueError('Landmark lies outside the source image')
            px, py = left + x * w / width, top + y * h / height
            targets[i] = np.exp(-((xx-px)**2 + (yy-py)**2) / (2 * 2.0**2))
            present[i] = 1
        if not present.any():
            raise ValueError('At least one reviewed landmark is required')
        return torch.from_numpy(canvas[None]), torch.from_numpy(targets), torch.from_numpy(present)


def train(root, output, epochs=1, size=256):
    root, output = Path(root), Path(output)
    manifest = json.loads((root / 'dataset.json').read_text())
    names = manifest.get('landmark_names')
    if not names or len(set(names)) != len(names):
        raise ValueError('A unique, reviewed landmark mapping is required')
    if any(sample.get('review_status') != 'approved' or not sample.get('reviewer')
           for sample in manifest['samples']):
        raise ValueError('Every sample must have an approved review')
    samples = split_by_patient(manifest['samples'])
    datasets = {split: LandmarkDataset(root, [s for s in samples if s['split'] == split], names, size)
                for split in ('train', 'validation', 'test')}
    torch.manual_seed(2026)
    np.random.seed(2026)
    model = UNet(classes=len(names))
    optimizer = torch.optim.Adam(model.parameters(), lr=0.0001)
    history = []
    for epoch in range(epochs):
        row = {'epoch': epoch + 1}
        for split in ('train', 'validation'):
            model.train(split == 'train')
            losses = []
            for image, target, present in DataLoader(datasets[split], batch_size=1):
                with torch.set_grad_enabled(split == 'train'):
                    logits = model(image)
                    loss = (((logits.sigmoid() - target) ** 2) * present[:, :, None, None]).sum() / (present.sum() * size * size)
                    if split == 'train':
                        optimizer.zero_grad()
                        loss.backward()
                        optimizer.step()
                losses.append(float(loss.detach()))
            row[split + '_loss'] = float(np.mean(losses))
        history.append(row)
    output.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), output / 'landmark-unet.pt')
    (output / 'training.json').write_text(json.dumps({'names': names, 'size': size, 'splits': samples,
        'history': history, 'inference_enabled': False, 'research_only': True}, indent=2))
    (output / 'manifest.json').write_text(json.dumps({'weights': 'landmark-unet.pt',
        'sha256': hashlib.sha256((output / 'landmark-unet.pt').read_bytes()).hexdigest(),
        'names': names, 'size': size, 'evaluation': 'landmark-evaluation.json',
        'inference_enabled': False, 'research_only': True}, indent=2))
    return history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--epochs', type=int, default=1)
    parser.add_argument('--size', type=int, default=256)
    args = parser.parse_args()
    if args.epochs < 1 or args.size < 32:
        parser.error('epochs must be positive and size at least 32')
    train(args.dataset, args.output, args.epochs, args.size)


if __name__ == '__main__':
    main()
