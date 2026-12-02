"""PyTorch data and metric helpers for reviewed four-chamber annotations."""

import json
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import torch
from torch.nn import functional as F
from torch.utils.data import Dataset

from .chamber_annotations import CLASS_MAPPING


CLASS_NAMES = [name for name, _ in sorted(CLASS_MAPPING.items(), key=lambda item: item[1])]
IMAGE_SIZE = 384


def load_annotation_manifest(path):
    """Load approved FOCUS exports or explicitly authorised external datasets."""
    path = Path(path)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    dataset = manifest.get("dataset")
    license_name = manifest.get("license") or manifest.get("usage_permission")
    if manifest.get("format_version") != 1 or not dataset or not license_name:
        raise ValueError("Expected dataset name, licence or usage permission")
    if dataset == "FOCUS" and license_name != "CC-BY-4.0":
        raise ValueError("FOCUS annotations must retain the CC-BY-4.0 licence")
    if dataset != "FOCUS" and (not str(manifest.get("source_url", "")).startswith(("https://", "http://"))
                              or not manifest.get("mapping_provenance")):
        raise ValueError("External datasets require a source URL and anatomical mapping provenance")
    if manifest.get("class_mapping") != CLASS_MAPPING or manifest.get("class_mapping_verified") is not True:
        raise ValueError("The five-class mapping must match the reviewed annotation schema")
    samples = manifest.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("The annotation manifest contains no samples")
    seen = set()
    for sample in samples:
        required = ("annotation_id", "image", "mask", "patient_group_id", "review_status", "reviewer", "source_license")
        if any(not sample.get(key) for key in required):
            raise ValueError("Every sample needs image, mask, patient group and review metadata")
        if sample["review_status"] != "approved" or sample.get("source_dataset") != dataset or sample["source_license"] != license_name:
            raise ValueError("Unapproved annotations or mismatched dataset provenance")
        if sample["annotation_id"] in seen:
            raise ValueError("Duplicate annotation ID in training manifest")
        seen.add(sample["annotation_id"])
        for key in ("image", "mask"):
            relative = Path(sample[key])
            candidate = (path.parent / relative).resolve()
            if relative.is_absolute() or ".." in relative.parts or path.parent.resolve() not in candidate.parents or not candidate.is_file():
                raise ValueError(f"Missing {key} file for annotation {sample['annotation_id']}")
        with Image.open(path.parent / sample["image"]) as image, Image.open(path.parent / sample["mask"]) as mask:
            labels = np.asarray(mask)
            if image.size != mask.size or labels.ndim != 2 or set(np.unique(labels)) != set(range(5)):
                raise ValueError("Require aligned masks with all five reviewed class IDs")
    return manifest


class ChamberMaskDataset(Dataset):
    """Load paired images and categorical masks without distorting panel geometry."""

    def __init__(self, samples, root, image_size=IMAGE_SIZE):
        self.samples = list(samples)
        self.root = Path(root)
        self.image_size = int(image_size)
        if self.image_size < 32:
            raise ValueError("Model input size must be at least 32 pixels")

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        sample = self.samples[index]
        image_path = self.root / sample["image"]
        mask_path = self.root / sample["mask"]
        with Image.open(image_path) as source_image, Image.open(mask_path) as source_mask:
            image = source_image.convert("L")
            labels = np.asarray(source_mask)
            if labels.ndim != 2 or not set(np.unique(labels)).issubset(range(5)):
                raise ValueError(f"Unsupported class ID in {sample['annotation_id']}")
            # Paletted PNGs store class IDs independently of their display colours.
            mask = Image.fromarray(labels.astype(np.uint8))
        if image.size != mask.size:
            raise ValueError(f"Image/mask dimensions differ for {sample['annotation_id']}")

        width, height = image.size
        scale = min(self.image_size / width, self.image_size / height)
        resized_width = max(1, round(width * scale))
        resized_height = max(1, round(height * scale))
        left = (self.image_size - resized_width) // 2
        top = (self.image_size - resized_height) // 2
        image = image.resize((resized_width, resized_height), Image.Resampling.BILINEAR)
        mask = mask.resize((resized_width, resized_height), Image.Resampling.NEAREST)

        image_array = np.zeros((self.image_size, self.image_size), dtype=np.float32)
        mask_array = np.zeros((self.image_size, self.image_size), dtype=np.uint8)
        image_array[top:top + resized_height, left:left + resized_width] = np.asarray(image, dtype=np.float32) / 255.0
        mask_array[top:top + resized_height, left:left + resized_width] = np.asarray(mask, dtype=np.uint8)
        if not set(np.unique(mask_array)).issubset(set(CLASS_MAPPING.values())):
            raise ValueError(f"Unsupported class ID in {sample['annotation_id']}")
        if set(np.unique(mask_array)) != set(CLASS_MAPPING.values()):
            raise ValueError(f"Annotation {sample['annotation_id']} must include all five classes")
        return {
            "image": torch.from_numpy(image_array[None]),
            "mask": torch.from_numpy(mask_array.astype(np.int64)),
            "annotation_id": sample["annotation_id"],
            "patient_group_id": sample["patient_group_id"],
        }


def split_by_patient(samples, validation_fraction=0.15, test_fraction=0.15, seed=2026):
    """Assign every image from one patient to the same deterministic split."""
    patient_ids = sorted({str(sample.get("patient_group_id", "")) for sample in samples})
    if len(patient_ids) < 3 or "" in patient_ids:
        raise ValueError("At least three identified patients are required for train/validation/test splits")
    if not 0 < validation_fraction < 1 or not 0 < test_fraction < 1 or validation_fraction + test_fraction >= 1:
        raise ValueError("Invalid split fractions")
    random.Random(seed).shuffle(patient_ids)
    validation_count = max(1, round(len(patient_ids) * validation_fraction))
    test_count = max(1, round(len(patient_ids) * test_fraction))
    while validation_count + test_count >= len(patient_ids):
        if validation_count >= test_count and validation_count > 1:
            validation_count -= 1
        elif test_count > 1:
            test_count -= 1
        else:
            raise ValueError("Not enough patients for nonempty train/validation/test splits")
    validation = set(patient_ids[:validation_count])
    test = set(patient_ids[validation_count:validation_count + test_count])
    split_rows = []
    for sample in samples:
        patient = str(sample["patient_group_id"])
        split = "validation" if patient in validation else "test" if patient in test else "train"
        split_rows.append({**sample, "split": split})
    groups = {name: {row["patient_group_id"] for row in split_rows if row["split"] == name}
              for name in ("train", "validation", "test")}
    if groups["train"] & groups["validation"] or groups["train"] & groups["test"] or groups["validation"] & groups["test"]:
        raise ValueError("Patient leakage detected across data splits")
    return split_rows


def augment_chamber_batch(images, masks):
    """Use paired transforms while preserving anatomical class identity."""
    flip = torch.rand(images.shape[0], device=images.device) < 0.5
    images = torch.where(flip[:, None, None, None], images.flip(-1), images)
    masks = torch.where(flip[:, None, None], masks.flip(-1), masks)
    # Mirroring moves a ventricle; it does not turn an LV into an RV.

    batch = images.shape[0]
    theta = torch.zeros((batch, 2, 3), dtype=images.dtype, device=images.device)
    scales = torch.empty(batch, device=images.device).uniform_(0.92, 1.08)
    theta[:, 0, 0] = 1.0 / scales
    theta[:, 1, 1] = 1.0 / scales
    theta[:, :, 2] = torch.empty((batch, 2), device=images.device).uniform_(-0.035, 0.035)
    grid = F.affine_grid(theta, images.shape, align_corners=False)
    mask_grid = F.affine_grid(theta, (batch, 1, *masks.shape[-2:]), align_corners=False)
    images = F.grid_sample(images, grid, mode="bilinear", padding_mode="zeros", align_corners=False)
    masks = F.grid_sample(masks[:, None].float(), mask_grid, mode="nearest", padding_mode="zeros", align_corners=False)[:, 0].long()
    gamma = torch.empty((batch, 1, 1, 1), device=images.device).uniform_(0.85, 1.15)
    images = (images.clamp(0, 1).pow(gamma) * (1 + torch.randn_like(images) * 0.02)).clamp(0, 1)
    return images, masks


def multiclass_dice_loss(logits, masks, epsilon=1e-6):
    """Soft Dice loss over four chambers; cross entropy also learns background."""
    if logits.ndim != 4 or logits.shape[1] != 5 or masks.shape != (logits.shape[0], *logits.shape[2:]):
        raise ValueError("Expected logits [N,5,H,W] and masks [N,H,W]")
    probabilities = logits.softmax(dim=1)
    targets = F.one_hot(masks.long(), num_classes=5).permute(0, 3, 1, 2).to(probabilities.dtype)
    intersection = (probabilities * targets).sum(dim=(0, 2, 3))
    denominator = (probabilities + targets).sum(dim=(0, 2, 3))
    dice = (2 * intersection + epsilon) / (denominator + epsilon)
    return 1 - dice[1:].mean()


def multiclass_loss(logits, masks):
    """Combine categorical pixel classification and chamber-region overlap."""
    return F.cross_entropy(logits, masks.long()) + multiclass_dice_loss(logits, masks)


def confusion_matrix(target, prediction, classes=5):
    target = np.asarray(target, dtype=np.int64).ravel()
    prediction = np.asarray(prediction, dtype=np.int64).ravel()
    if target.shape != prediction.shape or np.any((target < 0) | (target >= classes)) or np.any((prediction < 0) | (prediction >= classes)):
        raise ValueError("Invalid target or predicted class values")
    return np.bincount(target * classes + prediction, minlength=classes * classes).reshape(classes, classes)


def scores_from_confusion(matrix):
    matrix = np.asarray(matrix, dtype=np.float64)
    if matrix.shape != (5, 5) or not np.isfinite(matrix).all():
        raise ValueError("Expected a finite 5×5 confusion matrix")
    true_positive = np.diag(matrix)
    denominator_dice = matrix.sum(axis=1) + matrix.sum(axis=0)
    denominator_iou = denominator_dice - true_positive
    dice = [float(2 * tp / denom) if denom else None for tp, denom in zip(true_positive, denominator_dice)]
    iou = [float(tp / denom) if denom else None for tp, denom in zip(true_positive, denominator_iou)]
    return {name: {"dice": dice[index], "iou": iou[index], "pixels": int(matrix[index].sum())}
            for index, name in enumerate(CLASS_NAMES)}


def save_loss_plot(history, destination):
    """Draw train/validation loss traces with Pillow, avoiding another dependency."""
    from PIL import ImageDraw

    canvas = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(canvas)
    draw.text((18, 12), "Four-chamber U-Net loss (blue train, red validation)", fill="black")
    draw.line((48, 36, 48, 320, 610, 320), fill="black", width=1)
    top = max((max(row["train_loss"], row["validation_loss"]) for row in history), default=1.0) or 1.0
    for key, color in (("train_loss", "blue"), ("validation_loss", "red")):
        points = [(52 + 550 * index / max(len(history) - 1, 1), 318 - 270 * row[key] / top)
                  for index, row in enumerate(history)]
        if len(points) > 1:
            draw.line(points, fill=color, width=2)
    canvas.save(destination)
