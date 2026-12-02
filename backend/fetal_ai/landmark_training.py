"""Train research landmark heatmaps from reviewed, patient-grouped annotations."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torch.nn import functional as F
from torch.utils.data import Dataset, DataLoader

from .chamber_training import split_by_patient
from .segmentation import UNet
from .model_evidence import dataset_fingerprint, sha256_file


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


def landmark_loss(logits, targets, present):
    active = present.bool()
    if not active.any():
        raise ValueError("No annotated landmarks in batch")
    target = targets.flatten(2)[active]
    target = target / target.sum(dim=-1, keepdim=True).clamp_min(1e-12)
    log_probs = F.log_softmax(logits.flatten(2)[active], dim=-1)
    return -(target * log_probs).sum(dim=-1).mean()


def train(root, output, epochs=1, size=256):
    root, output = Path(root), Path(output)
    manifest_path = root / 'dataset.json'
    manifest = json.loads(manifest_path.read_text())
    names = manifest.get('landmark_names')
    if not names or len(set(names)) != len(names):
        raise ValueError('A unique, reviewed landmark mapping is required')
    if any(sample.get('review_status') != 'approved' or not sample.get('reviewer')
           for sample in manifest['samples']):
        raise ValueError('Every sample must have an approved review')
    if epochs < 1 or size < 32 or size % 4:
        raise ValueError('Positive epochs and a size divisible by four and at least 32 are required')
    digest = dataset_fingerprint(manifest_path, manifest['samples'])
    samples = split_by_patient(manifest['samples'])
    for split in ('train', 'validation', 'test'):
        missing = set(names) - {name for row in samples if row['split'] == split
                                for name, point in row.get('landmarks', {}).items() if point is not None}
        if missing:
            raise ValueError(f'{split} has no annotations for: {", ".join(sorted(missing))}')
    datasets = {split: LandmarkDataset(root, [s for s in samples if s['split'] == split], names, size)
                for split in ('train', 'validation', 'test')}
    torch.manual_seed(2026)
    np.random.seed(2026)
    model = UNet(classes=len(names))
    optimizer = torch.optim.Adam(model.parameters(), lr=0.0001)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, factor=0.5, patience=2)
    output.mkdir(parents=True, exist_ok=True)
    checkpoint = output / 'landmark-unet.pt'
    best_loss, best_epoch = float('inf'), 0
    history = []
    for epoch in range(epochs):
        row = {'epoch': epoch + 1, 'learning_rate': optimizer.param_groups[0]['lr']}
        for split in ('train', 'validation'):
            model.train(split == 'train')
            losses = []
            for image, target, present in DataLoader(datasets[split], batch_size=1, shuffle=split == 'train'):
                with torch.set_grad_enabled(split == 'train'):
                    logits = model(image)
                    loss = landmark_loss(logits, target, present)
                    if split == 'train':
                        optimizer.zero_grad()
                        loss.backward()
                        optimizer.step()
                losses.append(float(loss.detach()))
            row[split + '_loss'] = float(np.mean(losses))
        history.append(row)
        validation_loss = row['validation_loss']
        if not np.isfinite(validation_loss):
            raise ValueError('Nonfinite validation loss')
        scheduler.step(validation_loss)
        if validation_loss < best_loss:
            best_loss, best_epoch = validation_loss, row['epoch']
            torch.save(model.state_dict(), checkpoint)
        elif row['epoch'] - best_epoch >= 6:
            break
    common = {'names': names, 'size': size, 'sha256': sha256_file(checkpoint),
              'dataset_sha256': digest, 'best_epoch': best_epoch,
              'inference_enabled': False, 'research_only': True}
    (output / 'training.json').write_text(json.dumps({**common, 'splits': samples,
                                                       'history': history}, indent=2))
    (output / 'manifest.json').write_text(json.dumps({**common, 'weights': checkpoint.name,
                                                       'evaluation': 'landmark-evaluation.json'}, indent=2))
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
