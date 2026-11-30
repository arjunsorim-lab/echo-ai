"""Train a two-channel research U-Net from FOCUS and a verified patient split."""
import argparse
import csv
import hashlib
import io
import json
import random
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
import torch
from torch.nn import functional as F
from torch.utils.data import DataLoader

from .segmentation import FocusUNetV2, UNet
from .focus_preprocess import focus_canvas


def read_samples(archive, manifest, *, input_size):
    groups = {name: [] for name in ('train', 'validation', 'test')}
    patients = {}
    images = set()
    for row in manifest:
        split, patient, name = (row[key].strip() for key in ('split', 'patient', 'image'))
        if not patient or patients.setdefault(patient, split) != split or name in images:
            raise ValueError('Patient overlap, duplicate image, or missing patient identifier')
        images.add(name)
        path = Path(name)
        mask = path.parent.parent / 'annfiles_mask' / path.stem
        names = [name, f'{mask}-cardiac.png', f'{mask}-thorax.png']
        pictures = [Image.open(io.BytesIO(archive.read(member))).convert('L') for member in names]
        width, height = pictures[0].size
        if any(picture.size != (width, height) for picture in pictures):
            raise ValueError(f'Annotation dimensions do not match {name}')
        image, _ = focus_canvas(np.array(pictures[0]), size=input_size)
        masks = np.stack([
            focus_canvas(np.array(mask), size=input_size, mask=True)[0]
            for mask in pictures[1:]
        ])
        if not masks.any(axis=(1, 2)).all():
            raise ValueError(f'Empty reference mask: {name}')
        groups[split].append((torch.from_numpy(image[None]), torch.from_numpy(masks)))
    if not all(groups.values()):
        raise ValueError('All three patient splits must contain samples')
    return groups


def loss_for(logits, masks):
    # BCE learns pixel labels; per-mask Dice gives small cardiac regions equal weight.
    probabilities = logits.sigmoid()
    dice = (2 * (probabilities * masks).sum(dim=(2, 3)) + 1) / (
        (probabilities + masks).sum(dim=(2, 3)) + 1)
    return 0.5 * F.binary_cross_entropy_with_logits(logits, masks) + (1 - dice.mean())



def augment(images, masks):
    """Apply paired, anatomy-preserving transforms to each image and mask."""
    batch, _, height, width = images.shape
    device = images.device

    # The FOCUS targets are heart and thorax, so mirroring does not change label identity.
    flips = torch.tensor([random.random() < 0.5 for _ in range(batch)], device=device)
    images = torch.where(flips[:, None, None, None], images.flip(-1), images)
    masks = torch.where(flips[:, None, None, None], masks.flip(-1), masks)

    # Slight zooms and shifts mimic probe framing while keeping image/mask coordinates aligned.
    scales = [random.uniform(0.90, 1.10) for _ in range(batch)]
    shifts_x = [random.uniform(-0.04, 0.04) for _ in range(batch)]
    shifts_y = [random.uniform(-0.04, 0.04) for _ in range(batch)]
    theta = torch.zeros((batch, 2, 3), dtype=images.dtype, device=device)
    theta[:, 0, 0] = torch.tensor([1 / value for value in scales], device=device)
    theta[:, 1, 1] = torch.tensor([1 / value for value in scales], device=device)
    theta[:, 0, 2] = torch.tensor(shifts_x, device=device) * 2
    theta[:, 1, 2] = torch.tensor(shifts_y, device=device) * 2
    grid = F.affine_grid(theta, images.shape, align_corners=False)
    mask_grid = F.affine_grid(theta, masks.shape, align_corners=False)
    images = F.grid_sample(images, grid, mode='bilinear', padding_mode='zeros', align_corners=False)
    masks = F.grid_sample(masks, mask_grid, mode='nearest', padding_mode='zeros', align_corners=False)

    # Gamma and multiplicative speckle perturbations model common ultrasound intensity variation.
    gamma = torch.tensor([random.uniform(0.80, 1.20) for _ in range(batch)], device=device)
    images = images.clamp(0, 1).pow(gamma[:, None, None, None])
    images = (images * (1 + torch.randn_like(images) * 0.03)).clamp(0, 1)
    return images, masks


def dice_by_item(logits, masks):
    prediction = logits >= 0
    overlap = (prediction * masks).sum((2, 3))
    return 2 * overlap / (prediction.sum((2, 3)) + masks.sum((2, 3)))


def save_loss_plot(history, destination):
    """Save scalar train/validation loss traces without treating Dice lists as scalars."""
    plot = Image.new('RGB', (560, 300), 'white')
    draw = ImageDraw.Draw(plot)
    draw.text((20, 10), 'FOCUS loss by epoch (blue train, red validation)', fill='black')
    top = max(max(row['train'], row['validation']) for row in history)
    draw.line((35, 35, 35, 270, 540, 270), fill='black')
    for split, color in [('train', 'blue'), ('validation', 'red')]:
        points = [(40 + 490 * i / max(len(history) - 1, 1),
                   270 - 230 * row[split] / top)
                  for i, row in enumerate(history)]
        draw.line(points, fill=color, width=2)
        for x, y in points:
            draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=color)
    plot.save(destination)


def overfit(model_factory, rows, device, steps, initial_state=None):
    model = model_factory().to(device)
    if initial_state is not None:
        model.load_state_dict(initial_state)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)
    # Spread sample selection over training IDs instead of using near-adjacent frames.
    chosen = rows[::max(1, len(rows) // 6)][:6]
    x, y = [torch.stack(items).to(device) for items in zip(*chosen)]
    with torch.no_grad():
        initial = dice_by_item(model(x), y).mean(0).tolist()
    for index in range(steps):
        batch = slice(index % 2 * 3, (index % 2 + 1) * 3)
        optimizer.zero_grad(set_to_none=True)
        loss = loss_for(model(x[batch]), y[batch])
        loss.backward()
        optimizer.step()
        if (index + 1) % 20 == 0 or index + 1 == steps:
            with torch.no_grad():
                scores = dice_by_item(model(x), y).mean(0).tolist()
            print('Overfit', index + 1, scores, flush=True)
            if min(scores) >= 0.85:
                break
    return {'images': len(chosen), 'steps': index + 1, 'initial_dice': initial,
            'final_dice': scores, 'passed': min(scores) >= 0.85}


def train(args):
    torch.manual_seed(42)
    random.seed(42)
    torch.set_num_threads(4)
    if args.device != 'auto':
        device = torch.device(args.device)
    elif torch.cuda.is_available():
        device = torch.device('cuda')
    elif torch.backends.mps.is_available():
        device = torch.device('mps')
    else:
        device = torch.device('cpu')
    args.output.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.archive) as archive:
        if args.manifest is not None:
            with args.manifest.open(newline='') as manifest:
                data = read_samples(archive, csv.DictReader(manifest), input_size=args.input_size)
        else:
            with args.archive.open('rb') as stream:
                if hashlib.file_digest(stream, 'md5').hexdigest() != '6dbe819b119b58765e71b83a2d3c871f':
                    raise ValueError('The publisher split requires the checksum-verified FOCUS release')
            folders = {'training': 'train', 'validation': 'validation', 'testing': 'test'}
            rows = [{'image': member, 'split': folders[member.split('/')[0]], 'patient': member}
                    for member in sorted(archive.namelist())
                    if member.count('/') == 2 and '/images/' in member and member.lower().endswith('.png')]
            data = read_samples(archive, rows, input_size=args.input_size)
            if [len(data[key]) for key in ('train', 'validation', 'test')] != [200, 50, 50]:
                raise ValueError('Unexpected publisher split sizes')
    loaders = {key: DataLoader(rows, batch_size=args.batch_size, shuffle=key == 'train')
               for key, rows in data.items()}
    factory = FocusUNetV2 if args.architecture == 'focus-v2' else lambda: UNet(classes=2)
    initial_state = None
    initial_checkpoint = args.initial_checkpoint.expanduser() if args.initial_checkpoint else None
    if initial_checkpoint is not None:
        if args.architecture != 'focus-v2':
            raise ValueError('Warm-start checkpoints are currently supported for focus-v2 only')
        initial_state = torch.load(initial_checkpoint, map_location='cpu', weights_only=True)
    if args.overfit_steps:
        diagnostic = overfit(factory, data['train'], device, args.overfit_steps, initial_state)
        (args.output / 'overfit.json').write_text(json.dumps(diagnostic, indent=2))
        if not diagnostic['passed']:
            raise SystemExit('Six-image overfit test failed. Full training skipped.')
        if args.overfit_only:
            return
    model = factory().to(device)
    if initial_state is not None:
        model.load_state_dict(initial_state)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=0.0001)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode='max', patience=2, factor=0.5)
    best_epoch = 0
    history = []
    best = -1
    checkpoint = args.output / 'focus-unet.pt'
    for epoch in range(args.epochs):
        row = {}
        for split in ('train', 'validation'):
            training = split == 'train'
            model.train(training)
            losses = []
            scores = []
            for images, masks in loaders[split]:
                if training:
                    images, masks = augment(images, masks)
                images, masks = images.to(device), masks.to(device)
                with torch.set_grad_enabled(training):
                    logits = model(images)
                    loss = loss_for(logits, masks)
                    if not training:
                        scores.extend(dice_by_item(logits, masks).tolist())
                    if training:
                        optimizer.zero_grad()
                        loss.backward()
                        optimizer.step()
                losses.append(loss.item() * len(images))
            row[split] = sum(losses) / len(data[split])
        row['validation_dice'] = np.mean(scores, axis=0).tolist()
        row['learning_rate'] = optimizer.param_groups[0]['lr']
        validation_score = sum(row['validation_dice']) / 2
        scheduler.step(validation_score)
        history.append(row)
        print(epoch + 1, row, flush=True)
        if validation_score > best + 1e-4:
            best, best_epoch = validation_score, epoch + 1
            torch.save(model.state_dict(), checkpoint)
        (args.output / 'training-progress.json').write_text(json.dumps(history, indent=2))
        if epoch + 1 - best_epoch >= args.patience:
            break
    model.load_state_dict(torch.load(checkpoint, map_location=device, weights_only=True))
    model.eval()
    dice, iou, errors = [], [], []
    with torch.inference_mode():
        for images, masks in loaders['test']:
            pred = model(images.to(device)).cpu().sigmoid() >= 0.5
            area = pred.sum((2, 3))
            true_area = masks.sum((2, 3))
            overlap = (pred * masks).sum((2, 3))
            dice.extend((2 * overlap / (area + true_area)).tolist())
            iou.extend((overlap / (area + true_area - overlap)).tolist())
            valid = area[:, 1] > 0
            errors.extend((area[valid, 0] / area[valid, 1] - true_area[valid, 0] / true_area[valid, 1]).abs().tolist())
            if not (args.output / 'comparison.png').exists():
                canvas = Image.new('RGB', (768, 256))
                canvas.paste(Image.fromarray((images[0, 0].numpy() * 255).astype('uint8')), (0, 0))
                for column, mask in enumerate((masks[0], pred[0]), 1):
                    overlay = np.repeat((images[0, 0].numpy() * 160).astype('uint8')[..., None], 3, axis=2)
                    overlay[..., 0][mask[0].bool()] = 255
                    overlay[..., 1][mask[1].bool()] = 255
                    canvas.paste(Image.fromarray(overlay), (256 * column, 0))
                canvas.save(args.output / 'comparison.png')
    report = {'architecture': args.architecture, 'input_size': args.input_size,
              'augmentation': ['paired horizontal mirror', 'paired 0.90-1.10 zoom',
                               'paired +/-4% translation', 'image gamma 0.80-1.20',
                               'multiplicative speckle noise sigma 0.03'],
              'loss': '0.5 * BCEWithLogits + soft Dice loss',
              'initialized_from': str(initial_checkpoint) if initial_checkpoint else None,
              'initial_checkpoint_sha256': hashlib.sha256(initial_checkpoint.read_bytes()).hexdigest()
              if initial_checkpoint else None,
              'best_epoch': best_epoch, 'device': str(device), 'split_sizes': {key: len(rows) for key, rows in data.items()},
              'loss': history, 'dice_heart_thorax': np.mean(dice, axis=0).tolist(),
              'iou_heart_thorax': np.mean(iou, axis=0).tolist(),
              'area_ratio_mae': float(np.mean(errors)) if errors else None,
              'area_ratio_cases': len(errors), 'sha256': hashlib.sha256(checkpoint.read_bytes()).hexdigest()}
    (args.output / 'evaluation.json').write_text(json.dumps(report, indent=2))
    manifest = {'architecture': args.architecture, 'input_size': args.input_size,
                'weights': checkpoint.name, 'sha256': report['sha256'],
                'initialized_from_sha256': report['initial_checkpoint_sha256'],
                'version': f'FOCUS {args.architecture} {args.input_size}px epoch {best_epoch}, research only'}
    (args.output / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    save_loss_plot(history, args.output / 'loss.png')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--manifest', type=Path, help='Optional patient mapping CSV with image, patient, split columns. Defaults to the publisher partitions.')
    parser.add_argument('output', type=Path)
    parser.add_argument('--epochs', type=int, default=5, choices=range(1, 101))
    parser.add_argument('--batch-size', type=int, default=4, choices=range(1, 17))
    parser.add_argument('--device', choices=('auto', 'cpu', 'mps', 'cuda'), default='auto')
    parser.add_argument('--architecture', choices=('focus-v2', 'legacy'), default='focus-v2')
    parser.add_argument('--input-size', type=int, default=384, choices=(256, 320, 384, 448, 512),
                        help='Square letterbox size; higher values preserve more source detail.')
    parser.add_argument('--initial-checkpoint', type=Path,
                        help='Optional matching focus-v2 state dictionary for fine tuning at higher resolution.')
    parser.add_argument('--overfit-steps', type=int, default=150, choices=range(1, 1001))
    parser.add_argument('--overfit-only', action='store_true')
    parser.add_argument('--patience', type=int, default=6)
    train(parser.parse_args())
