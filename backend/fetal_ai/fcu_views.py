"""Standalone FCU view annotation and research classification. No clinical database access."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

import numpy as np
from PIL import Image

VIEWS = (
    'Four-chamber view', 'Left ventricular outflow tract (LVOT)',
    'Right ventricular outflow tract (RVOT)', 'Three-vessel-and-trachea view (3VT)',
    'Abdominal transverse view',
)
FIELDS = ('image_path', 'sample_id', 'patient_id', 'anatomical_view', 'reviewer', 'verification_status')
MEMBER = re.compile(r'fcu-data/(A\d+)/(\d+)\.jpg', re.I)


def prepare(archive, root):
    """Copy only expected image members and make one contact sheet per sample."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    with ZipFile(archive) as source:
        groups = {}
        for member in source.namelist():
            match = MEMBER.fullmatch(member)
            if match:
                sample, number = match.groups()
                group = groups.setdefault(sample, {})
                if int(number) in group:
                    raise ValueError('Duplicate numbered image')
                group[int(number)] = member
        if len(groups) != 30 or any(set(images) != set(range(1, 6)) for images in groups.values()):
            raise ValueError('Expected the FCU release layout of 30 samples with five images each')
        root.mkdir(parents=True, exist_ok=False)
        (root / 'contact_sheets').mkdir()
        rows = []
        for sample, images in sorted(groups.items()):
            figure, axes = plt.subplots(1, 5, figsize=(18, 3.7), layout='constrained')
            figure.suptitle(f'{sample} · numbered source images')
            for number, axis in enumerate(axes, 1):
                raw = source.read(images[number])
                with Image.open(io.BytesIO(raw)) as image:
                    axis.imshow(image.convert('RGB'))
                axis.set_title(str(number))
                axis.axis('off')
                relative = Path('images') / sample / f'{number}.jpg'
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
                rows.append(dict(zip(FIELDS, (relative.as_posix(), sample, '', '', '', 'unverified'))))
            figure.savefig(root / 'contact_sheets' / f'{sample}.png', dpi=150)
            plt.close(figure)
    write_manifest(root / 'annotations.csv', rows)


def read_manifest(path):
    with path.open(newline='', encoding='utf-8') as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != list(FIELDS):
            raise ValueError('Unexpected annotation CSV columns')
        rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError('Malformed annotation CSV row')
    return rows


def write_manifest(path, rows):
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile(mode='w', newline='', encoding='utf-8',
                            dir=path.parent, delete=False) as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    Path(handle.name).replace(path)


def review(root, sample):
    """Record reviewer-supplied evidence; file number never implies a view."""
    path = root / 'annotations.csv'
    rows = read_manifest(path)
    group = [row for row in rows if row['sample_id'] == sample]
    if len(group) != 5:
        raise ValueError('Expected five images for the selected sample')
    print(f"Open this contact sheet: {root / 'contact_sheets' / (sample + '.png')}")
    reviewer = input('Reviewer identifier: ').strip()
    if not reviewer:
        raise ValueError('Reviewer identifier is required')
    patient = input('Confirmed pseudonymous patient ID (blank if unknown): ').strip()
    confirmed_ids = {row['patient_id'] for row in group if row['verification_status'] == 'verified'}
    if confirmed_ids and confirmed_ids != {patient}:
        raise ValueError('Patient ID differs from the existing verified rows')
    for index, view in enumerate(VIEWS, 1):
        print(f'{index}. {view}')
    for row in group:
        choice = input(f"{row['image_path']} [{row['anatomical_view'] or 'unverified'}], view number, blank to keep, or x to clear: ").strip()
        if not choice:
            continue
        if choice.lower() == 'x':
            row.update(patient_id='', anatomical_view='', reviewer='', verification_status='unverified')
            continue
        if choice not in ('1', '2', '3', '4', '5') or not patient:
            raise ValueError('A valid view and confirmed patient ID are required')
        row.update(patient_id=patient, anatomical_view=VIEWS[int(choice) - 1],
                   reviewer=reviewer, verification_status='verified')
    if input('Type VERIFY to save the reviewed assignments: ').strip() == 'VERIFY':
        write_manifest(path, rows)


def verified_rows(path):
    rows = []
    seen = set()
    groups = {}
    for row in read_manifest(path):
        if row['verification_status'] != 'verified':
            continue
        patient = row['patient_id'].strip()
        relative = PurePosixPath(row['image_path'])
        parts = relative.parts
        if (not patient or not row['reviewer'].strip() or row['anatomical_view'] not in VIEWS
                or len(parts) != 3 or parts[:2] != ('images', row['sample_id'])
                or re.fullmatch(r'A\d+', row['sample_id']) is None
                or relative.name not in {f'{index}.jpg' for index in range(1, 6)}
                or relative in seen):
            raise ValueError(f"Invalid verified entry: {row['image_path']}")
        if groups.setdefault(row['sample_id'], patient) != patient:
            raise ValueError('Inconsistent patient grouping within a sample')
        image = (path.parent / relative).resolve()
        if not image.is_relative_to(path.parent.resolve()) or not image.is_file():
            raise ValueError('Verified image does not exist inside the dataset')
        seen.add(relative)
        rows.append({**row, 'patient_group_id': patient})
    if not rows:
        raise ValueError('No verified views with confirmed patient grouping')
    return rows


def make_splits(rows, seed=2026):
    from .chamber_training import split_by_patient

    result = split_by_patient(rows, seed=seed)
    for split in ('train', 'validation', 'test'):
        if {row['anatomical_view'] for row in result if row['split'] == split} != set(VIEWS):
            raise ValueError(f'{split} split must contain verified examples of all five views')
    return result


def build_model(pretrained):
    from torch import nn
    from torchvision.models import ResNet18_Weights, resnet18

    model = resnet18(weights=ResNet18_Weights.DEFAULT if pretrained else None)
    model.fc = nn.Linear(model.fc.in_features, len(VIEWS))
    return model


def train(manifest, output, epochs, seed, pretrained, patience=4):
    import torch
    from torch.utils.data import DataLoader, Dataset
    from .dataset_validation import validate_dataset
    from .resnet18_inference import PREPROCESSING, prepare_image

    splits = make_splits(verified_rows(manifest), seed)
    if epochs < 1 or patience < 1:
        raise ValueError('Epochs and early stopping patience must be positive')
    provenance_path = manifest.with_name('provenance.json')
    if not provenance_path.is_file():
        raise ValueError('A reviewed provenance.json is required before training')
    provenance = json.loads(provenance_path.read_text())
    if (not provenance.get('dataset_source') or not provenance.get('license')
            or not provenance.get('reviewed_by') or provenance.get('scanner_overlays_removed') is not True):
        raise ValueError('Dataset source, license and reviewer-confirmed removal of scanner overlays are required')
    errors = validate_dataset(splits, manifest.parent, VIEWS)
    if errors:
        raise ValueError('; '.join(errors))
    fingerprints = set()
    for row in splits:
        with Image.open(manifest.parent / row['image_path']) as image:
            fingerprint = hashlib.sha256(prepare_image(image).numpy().tobytes()).digest()
        if fingerprint in fingerprints:
            raise ValueError('Duplicate classifier inputs after preprocessing')
        fingerprints.add(fingerprint)
    inventory = sorted((row['image_path'],
                        hashlib.sha256((manifest.parent / row['image_path']).read_bytes()).hexdigest())
                       for row in splits)
    digest = hashlib.sha256(json.dumps([splits, inventory, provenance], sort_keys=True).encode()).hexdigest()
    torch.manual_seed(seed)

    class Views(Dataset):
        def __init__(self, split):
            self.rows = [row for row in splits if row['split'] == split]

        def __len__(self):
            return len(self.rows)

        def __getitem__(self, index):
            row = self.rows[index]
            with Image.open(manifest.parent / row['image_path']) as image:
                return prepare_image(image), VIEWS.index(row['anatomical_view'])

    loaders = {name: DataLoader(Views(name), batch_size=8, shuffle=name == 'train')
               for name in ('train', 'validation', 'test')}
    device = 'mps' if torch.backends.mps.is_available() else 'cpu'
    model = build_model(pretrained).to(device)
    loss_fn = torch.nn.CrossEntropyLoss()
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-4)

    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode='min', patience=1)

    def assess(loader):
        model.eval()
        matrix = np.zeros((len(VIEWS), len(VIEWS)), dtype=np.int64)
        loss_total = 0
        with torch.inference_mode():
            for images, labels in loader:
                logits = model(images.to(device))
                loss_total += loss_fn(logits, labels.to(device)).item() * len(labels)
                predicted = logits.argmax(dim=1).cpu().numpy()
                np.add.at(matrix, (labels.numpy(), predicted), 1)
        return matrix, loss_total / len(loader.dataset)

    output.mkdir(parents=True, exist_ok=False)
    best_score = -1
    checkpoint = output / 'resnet18.pt'
    history = []
    stalled = 0
    for epoch in range(1, epochs + 1):
        model.train()
        train_loss = 0
        for images, labels in loaders['train']:
            optimizer.zero_grad()
            loss = loss_fn(model(images.to(device)), labels.to(device))
            loss.backward()
            optimizer.step()
            train_loss += loss.item() * len(labels)
        matrix, validation_loss = assess(loaders['validation'])
        score = float(np.mean(matrix.diagonal() / matrix.sum(axis=1)))
        history.append({'epoch': epoch, 'train_loss': train_loss / len(loaders['train'].dataset),
                        'validation_loss': validation_loss, 'validation_macro_recall': score,
                        'validation_accuracy': float(np.trace(matrix) / matrix.sum()),
                        'learning_rate': optimizer.param_groups[0]['lr']})
        scheduler.step(validation_loss)
        if score > best_score:
            stalled = 0
            best_score = score
            torch.save(model.state_dict(), checkpoint)
        else:
            stalled += 1
            if stalled >= patience:
                break
    model.load_state_dict(torch.load(checkpoint, map_location=device, weights_only=True))
    matrix, test_loss = assess(loaders['test'])
    report = summarize(matrix)
    checkpoint_hash = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    counts = {split: {view: sum(row['split'] == split and row['anatomical_view'] == view
                               for row in splits) for view in VIEWS} for split in loaders}
    report.update(seed=seed, epochs=len(history), pretrained=pretrained, split='test',
                  selection_metric='validation macro recall', best_validation_macro_recall=best_score,
                  test_loss=test_loss, history=history, class_distribution=counts, provenance=provenance,
                  dataset_sha256=digest, checkpoint_sha256=checkpoint_hash, preprocessing=PREPROCESSING,
                  patient_independent=True)
    payload = json.dumps(report, indent=2).encode()
    (output / 'evaluation.json').write_bytes(payload)
    spec = {'task': 'verified-anatomical-view', 'architecture': 'resnet18', 'classes': list(VIEWS),
            'weights': checkpoint.name, 'sha256': checkpoint_hash, 'dataset_sha256': digest,
            'preprocessing': PREPROCESSING, 'evaluation': 'evaluation.json',
            'evaluation_sha256': hashlib.sha256(payload).hexdigest(), 'inference_enabled': False}
    (output / 'manifest.json').write_text(json.dumps(spec, indent=2))
    (output / 'splits.json').write_text(json.dumps(splits, indent=2))


def summarize(matrix):
    """Rows are reviewed views; columns are predictions."""
    per_class = {}
    for index, view in enumerate(VIEWS):
        true = int(matrix[index, index])
        actual = int(matrix[index, :].sum())
        predicted = int(matrix[:, index].sum())
        per_class[view] = {
            'support': actual, 'precision': true / predicted if predicted else None,
            'recall': true / actual if actual else None,
            'f1': 2 * true / (actual + predicted) if actual + predicted else None,
        }
    return {'views': list(VIEWS), 'confusion_matrix': matrix.tolist(),
            'accuracy': float(np.trace(matrix) / matrix.sum()) if matrix.sum() else None,
            'per_class': per_class}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest='command', required=True)
    setup = commands.add_parser('prepare')
    setup.add_argument('archive', type=Path)
    setup.add_argument('root', type=Path)
    annotate = commands.add_parser('review')
    annotate.add_argument('root', type=Path)
    annotate.add_argument('sample')
    fit = commands.add_parser('train')
    fit.add_argument('manifest', type=Path)
    fit.add_argument('output', type=Path)
    fit.add_argument('--epochs', type=int, default=10)
    fit.add_argument('--patience', type=int, default=4)
    fit.add_argument('--seed', type=int, default=2026)
    fit.add_argument('--pretrained', action='store_true', help='Use torchvision ImageNet weights')
    args = cli.parse_args()
    if args.command == 'prepare':
        prepare(args.archive, args.root)
    elif args.command == 'review':
        review(args.root, args.sample)
    else:
        try:
            train(args.manifest, args.output, args.epochs, args.seed, args.pretrained, args.patience)
        except ValueError as exc:
            cli.error(str(exc))


if __name__ == '__main__':
    main()
