"""Evaluate a five-class chamber U-Net on a saved patient-level split."""

import argparse
import hashlib
import json
import os
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import torch
from torch.utils.data import DataLoader

from .chamber_annotations import CLASS_MAPPING
from .chamber_training import (
    CLASS_NAMES, ChamberMaskDataset, confusion_matrix, load_annotation_manifest,
    scores_from_confusion, split_by_patient,
)
from .model_evidence import chamber_protocol_passes, dataset_fingerprint, sha256_file
from .segmentation import UNet


PALETTE = np.asarray([
    (12, 12, 12), (238, 89, 89), (80, 145, 245), (242, 190, 66), (67, 175, 126)
], dtype=np.uint8)


def load_model(manifest_path, device):
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("architecture") != "echo-unet5" or manifest.get("class_mapping") != CLASS_MAPPING:
        raise ValueError("Model manifest does not define the five reviewed chamber classes")
    if manifest.get("class_mapping_verified") is not True:
        raise ValueError("The model class mapping has not been verified")
    checkpoint = manifest_path.parent / manifest["checkpoint"]
    if hashlib.sha256(checkpoint.read_bytes()).hexdigest() != manifest.get("checkpoint_sha256"):
        raise ValueError("Checkpoint hash does not match the model manifest")
    model = UNet(classes=5).to(device)
    state = torch.load(checkpoint, map_location=device, weights_only=True)
    model.load_state_dict(state, strict=True)
    return model.eval(), manifest


def _letterbox_geometry(width, height, image_size):
    scale = min(image_size / width, image_size / height)
    resized_width = max(1, round(width * scale))
    resized_height = max(1, round(height * scale))
    return ((image_size - resized_width) // 2, (image_size - resized_height) // 2,
            resized_width, resized_height)


def restore_to_source(labels, source_size, image_size):
    width, height = source_size
    left, top, resized_width, resized_height = _letterbox_geometry(width, height, image_size)
    inner = Image.fromarray(np.asarray(labels[top:top + resized_height, left:left + resized_width], dtype=np.uint8))
    return np.asarray(inner.resize((width, height), Image.Resampling.NEAREST), dtype=np.uint8)


def letterbox_labels(labels, image_size):
    """Place a source-coordinate label map in the same geometry as Dataset input."""
    height, width = labels.shape
    left, top, resized_width, resized_height = _letterbox_geometry(width, height, image_size)
    resized = Image.fromarray(np.asarray(labels, dtype=np.uint8)).resize(
        (resized_width, resized_height), Image.Resampling.NEAREST)
    output = np.zeros((image_size, image_size), dtype=np.uint8)
    output[top:top + resized_height, left:left + resized_width] = np.asarray(resized, dtype=np.uint8)
    return output


def overlay_comparison(image, truth, prediction, destination):
    source = Image.open(image).convert("RGB")
    truth_overlay = source.copy()
    predicted_overlay = source.copy()
    truth_pixels = np.asarray(truth, dtype=np.uint8)
    predicted_pixels = np.asarray(prediction, dtype=np.uint8)
    source_array = np.asarray(source, dtype=np.uint8)
    for class_id in range(1, 5):
        truth_mask = truth_pixels == class_id
        predicted_mask = predicted_pixels == class_id
        truth_overlay_array = np.asarray(truth_overlay).copy()
        predicted_overlay_array = np.asarray(predicted_overlay).copy()
        truth_overlay_array[truth_mask] = (source_array[truth_mask] * 0.45 + PALETTE[class_id] * 0.55).astype(np.uint8)
        predicted_overlay_array[predicted_mask] = (source_array[predicted_mask] * 0.45 + PALETTE[class_id] * 0.55).astype(np.uint8)
        truth_overlay = Image.fromarray(truth_overlay_array)
        predicted_overlay = Image.fromarray(predicted_overlay_array)
    width, height = source.size
    output = Image.new("RGB", (width * 3, height + 28), "white")
    draw = ImageDraw.Draw(output)
    output.paste(source, (0, 28))
    output.paste(truth_overlay, (width, 28))
    output.paste(predicted_overlay, (width * 2, 28))
    draw.text((8, 6), "Source", fill="black")
    draw.text((width + 8, 6), "Reviewed mask", fill="black")
    draw.text((width * 2 + 8, 6), "Model output", fill="black")
    output.save(destination)


def paired_patient_bootstrap(candidate, baseline, patients, *, repeats=2000, seed=2026):
    groups = sorted(set(patients))
    candidate_by_patient = {group: float(np.mean([candidate[i] for i, p in enumerate(patients) if p == group])) for group in groups}
    baseline_by_patient = {group: float(np.mean([baseline[i] for i, p in enumerate(patients) if p == group])) for group in groups}
    deltas = np.asarray([candidate_by_patient[group] - baseline_by_patient[group] for group in groups])
    rng = np.random.default_rng(seed)
    samples = np.asarray([
        rng.choice(deltas, size=len(deltas), replace=True).mean() for _ in range(repeats)
    ])
    return {
        "patient_count": len(groups),
        "mean_macro_dice_delta": float(deltas.mean()),
        "ci_95_percent": [float(np.quantile(samples, 0.025)), float(np.quantile(samples, 0.975))],
        "method": "paired bootstrap resampling of patient-group mean four-chamber Dice",
    }


def verify_dpc_class_mapping(checkpoint_path: Path, manifest_path: Path | None) -> dict[int, int]:
    """Independently verify DPC checkpoint class mapping before using it as a named baseline."""
    if manifest_path is None or not manifest_path.exists():
        raise ValueError("DPC checkpoint class mapping must be independently verified via --dpc-mapping-manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("verified_by"):
        raise ValueError("DPC mapping manifest must include verified_by")
    checkpoint_sha256 = hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()
    if manifest.get("checkpoint_sha256") != checkpoint_sha256:
        raise ValueError("DPC mapping manifest checkpoint_sha256 does not match the checkpoint file")
    raw_mapping = manifest.get("mapping")
    if not isinstance(raw_mapping, dict) or set(map(str, raw_mapping.keys())) != {"0", "1", "2", "3", "4"}:
        raise ValueError("DPC mapping manifest must define an explicit mapping for channels 0..4")
    mapping = {int(k): int(v) for k, v in raw_mapping.items()}
    if set(mapping.values()) != set(range(5)):
        raise ValueError("DPC class mapping must match each verified chamber and background exactly once")
    return mapping


def _dpc_to_training_ids(dpc_labels, mapping):
    """Map only independently verified DPC channel names into this annotation schema."""
    output = np.zeros_like(dpc_labels, dtype=np.uint8)
    for old, new in mapping.items():
        output[np.asarray(dpc_labels) == old] = new
    return output


def evaluate(args):
    device = torch.device(args.device if args.device != "auto" else
                          ("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"))
    model, model_manifest = load_model(args.model_manifest, device)
    dataset_path = args.dataset / "dataset.json"
    dataset_manifest = load_annotation_manifest(dataset_path)
    dataset_hash = dataset_fingerprint(dataset_path, dataset_manifest["samples"], mask_keys=("mask",))
    split_hash = sha256_file(args.split_file)
    if (dataset_hash != model_manifest.get("dataset_sha256")
            or split_hash != model_manifest.get("patient_split_sha256")):
        raise ValueError("Dataset or patient split checksum does not match training")
    split_file = json.loads(args.split_file.read_text(encoding="utf-8"))
    expected = split_by_patient(dataset_manifest["samples"], seed=split_file["seed"])
    if split_file["samples"] != [{key: row[key] for key in ("annotation_id", "patient_group_id", "split")}
                               for row in expected]:
        raise ValueError("Patient split does not match the training dataset")
    protocol_path = getattr(args, "acceptance_protocol", None)
    protocol = json.loads(protocol_path.read_text()) if protocol_path else None
    split_by_id = {sample["annotation_id"]: sample["split"] for sample in split_file["samples"]}
    samples = [sample for sample in dataset_manifest["samples"]
               if split_by_id.get(sample["annotation_id"]) == args.split]
    if not samples:
        raise ValueError(f"No samples were assigned to {args.split}")
    dataset = ChamberMaskDataset(samples, args.dataset, model_manifest["input_size"])
    loader = DataLoader(dataset, batch_size=1, shuffle=False, num_workers=0)

    args.output.mkdir(parents=True, exist_ok=True)
    matrix = np.zeros((5, 5), dtype=np.int64)
    sample_macro = []
    sample_by_patient = []
    candidate_masks = []
    truth_masks = []
    source_images = []
    baseline_masks = []
    baseline_macro = []
    baseline_mapping_verified = False
    dpc_mapping = None
    if args.baseline_dpc_checkpoint:
        dpc_mapping = verify_dpc_class_mapping(args.baseline_dpc_checkpoint, getattr(args, "dpc_mapping_manifest", None))
        baseline_mapping_verified = True
        from .chamber_segmentation import segment_unlabelled

    with torch.inference_mode():
        for index, batch in enumerate(loader):
            images = batch["image"].to(device)
            sample = samples[index]
            source_path = args.dataset / sample["image"]
            with Image.open(args.dataset / sample["mask"]) as mask:
                truth = np.asarray(mask, dtype=np.uint8)
            predicted_labels = model(images).argmax(dim=1)[0].cpu().numpy().astype(np.uint8)
            # Score real source pixels so model-input padding cannot affect the comparison.
            prediction = restore_to_source(predicted_labels, truth.shape[::-1], model_manifest["input_size"])
            sample_matrix = confusion_matrix(truth, prediction)
            matrix += sample_matrix
            sample_scores = scores_from_confusion(sample_matrix)
            chamber_dice = [sample_scores[name]["dice"] for name in CLASS_NAMES[1:]]
            sample_macro.append(float(np.mean(chamber_dice)))
            sample_by_patient.append(batch["patient_group_id"][0])
            candidate_masks.append(prediction)
            truth_masks.append(truth)
            source_images.append(source_path)
            if args.baseline_dpc_checkpoint:
                image_array = np.asarray(Image.open(source_path).convert("L"))
                baseline_result = segment_unlabelled(image_array, args.baseline_dpc_checkpoint)
                baseline_prediction = _dpc_to_training_ids(baseline_result["labels"], dpc_mapping)
                baseline_masks.append(baseline_prediction)
                baseline_scores = scores_from_confusion(confusion_matrix(truth, baseline_prediction))
                baseline_macro.append(float(np.mean([baseline_scores[name]["dice"] for name in CLASS_NAMES[1:]])))

    candidate_scores = scores_from_confusion(matrix)
    report = {
        "split": args.split,
        "sample_count": len(samples),
        "source_image_count": len({sample["image"] for sample in samples}),
        "dataset_sha256": dataset_hash,
        "checkpoint_sha256": model_manifest["checkpoint_sha256"],
        "patient_split_sha256": split_hash,
        "acceptance_protocol": protocol,
        "patient_count": len(set(sample_by_patient)),
        "class_mapping": CLASS_MAPPING,
        "per_class": candidate_scores,
        "confusion_matrix": matrix.tolist(),
        "metric_geometry": "original source pixels",
        "research_only": True,
    }
    if args.baseline_dpc_checkpoint:
        comparison = paired_patient_bootstrap(sample_macro, baseline_macro, sample_by_patient)
        baseline_matrix = np.zeros((5, 5), dtype=np.int64)
        for truth, prediction in zip(truth_masks, baseline_masks):
            baseline_matrix += confusion_matrix(truth, prediction)
        report["baseline"] = {
            "model": "DPC-MSGATNet author checkpoint",
            "per_class": scores_from_confusion(baseline_matrix),
            "confusion_matrix": baseline_matrix.tolist(),
        }
        report["paired_comparison"] = comparison
        all_classes_non_degraded = all(
            (candidate_scores[name]["dice"] or 0) >= (report["baseline"]["per_class"][name]["dice"] or 0) - 0.01
            for name in CLASS_NAMES[1:]
        )
        report["paired_comparison_passed"] = bool(
            comparison["patient_count"] >= 10 and comparison["ci_95_percent"][0] > 0
            and all_classes_non_degraded and baseline_mapping_verified
        )
    report["inference_eligible"] = (
        chamber_protocol_passes(protocol, report, CLASS_NAMES[1:])
        and report.get("paired_comparison_passed", True)
    )

    for index, (source_path, truth, prediction) in enumerate(zip(source_images, truth_masks, candidate_masks)):
        overlay_comparison(source_path, truth, prediction, args.output / f"{index:04d}-overlay.png")

    (args.output / "confusion-matrix.json").write_text(json.dumps(matrix.tolist(), indent=2), encoding="utf-8")
    _save_confusion_image(matrix, args.output / "confusion-matrix.png")
    (args.output / "evaluation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Absolute criteria always apply; a supplied baseline must also pass the paired comparison.
    manifest_path = Path(args.model_manifest)
    model_manifest["independent_test_evaluation"] = {
        "split": args.split,
        "report": Path(os.path.relpath(args.output / "evaluation.json", manifest_path.parent)).as_posix(),
        "eligible": report["inference_eligible"],
        "sha256": hashlib.sha256((args.output / "evaluation.json").read_bytes()).hexdigest(),
    }
    model_manifest["inference_enabled"] = report["inference_eligible"] is True
    manifest_path.write_text(json.dumps(model_manifest, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def _save_confusion_image(matrix, destination):
    from PIL import ImageDraw

    size = 5
    cell = 92
    image = Image.new("RGB", (cell * (size + 1), cell * (size + 1)), "white")
    draw = ImageDraw.Draw(image)
    maximum = max(int(matrix.max()), 1)
    for row in range(size):
        draw.text((cell - 80, (row + 1) * cell + 35), CLASS_NAMES[row][:12], fill="black")
        draw.text(((row + 1) * cell + 5, cell - 20), CLASS_NAMES[row][:12], fill="black")
        for column in range(size):
            value = int(matrix[row, column])
            intensity = round(245 - 150 * value / maximum)
            x, y = (column + 1) * cell, (row + 1) * cell
            draw.rectangle((x, y, x + cell, y + cell), fill=(intensity, intensity, 255))
            draw.text((x + 34, y + 38), str(value), fill="black")
    image.save(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--split-file", type=Path, required=True)
    parser.add_argument("--model-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("validation", "test"), default="test")
    parser.add_argument("--baseline-dpc-checkpoint", type=Path)
    parser.add_argument("--dpc-mapping-manifest", type=Path)
    parser.add_argument("--acceptance-protocol", type=Path)
    parser.add_argument("--device", choices=("auto", "cpu", "mps", "cuda"), default="auto")
    evaluate(parser.parse_args())


if __name__ == "__main__":
    main()
