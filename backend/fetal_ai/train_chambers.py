"""Train a five-class U-Net from authorised, expert-approved chamber masks."""

import argparse
import hashlib
import json
import random
from pathlib import Path

from .model_evidence import dataset_fingerprint, sha256_file

import numpy as np
import torch
from torch.utils.data import DataLoader

from .chamber_annotations import CLASS_MAPPING
from .chamber_training import (
    ChamberMaskDataset, augment_chamber_batch, load_annotation_manifest,
    multiclass_loss, save_loss_plot, split_by_patient,
)
from .segmentation import UNet


def select_device(requested):
    if requested != "auto":
        return torch.device(requested)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def train(args):
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)
    device = select_device(args.device)
    manifest_path = args.dataset / "dataset.json"
    manifest = load_annotation_manifest(manifest_path)
    if manifest["dataset"] == "FOCUS":
        from .evaluate_focus_external import FOCUS_MD5

        grouping = manifest.get("patient_grouping") or {}
        if (grouping.get("archive_md5") != FOCUS_MD5
                or any(not isinstance(grouping.get(key), str) or not grouping[key].strip()
                       for key in ("verified_by", "evidence_reference"))):
            raise ValueError("FOCUS training requires documented patient grouping tied to the source archive")
    dataset_hash = dataset_fingerprint(manifest_path, manifest["samples"], mask_keys=("mask",))
    samples = split_by_patient(manifest["samples"], seed=args.seed)
    groups = {name: {item["patient_group_id"] for item in samples if item["split"] == name}
              for name in ("train", "validation", "test")}
    if any(not [item for item in samples if item["split"] == name]
           for name in ("train", "validation", "test")):
        raise ValueError("Each patient-level split must contain at least one sample")
    if groups["train"] & groups["validation"] or groups["train"] & groups["test"] or groups["validation"] & groups["test"]:
        raise ValueError("Patient leakage detected before training")

    args.output.mkdir(parents=True, exist_ok=True)
    model = UNet(classes=5).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.learning_rate)
    generator = torch.Generator().manual_seed(args.seed)
    datasets = {
        name: ChamberMaskDataset([item for item in samples if item["split"] == name],
                                args.dataset, args.image_size)
        for name in ("train", "validation")
    }
    loaders = {
        "train": DataLoader(datasets["train"], batch_size=args.batch_size, shuffle=True,
                            generator=generator, num_workers=0),
        "validation": DataLoader(datasets["validation"], batch_size=args.batch_size,
                                 shuffle=False, num_workers=0),
    }

    history = []
    best_validation = float("inf")
    checkpoint_path = args.output / "chamber-unet5.pth"
    for epoch in range(args.epochs):
        row = {"epoch": epoch + 1}
        for split in ("train", "validation"):
            training = split == "train"
            model.train(training)
            losses = []
            for batch in loaders[split]:
                images = batch["image"].to(device)
                masks = batch["mask"].to(device)
                if training:
                    images, masks = augment_chamber_batch(images, masks)
                    optimizer.zero_grad(set_to_none=True)
                with torch.set_grad_enabled(training):
                    logits = model(images)
                    loss = multiclass_loss(logits, masks)
                    if training:
                        loss.backward()
                        optimizer.step()
                losses.append(float(loss.detach().cpu()))
            row[f"{split}_loss"] = float(np.mean(losses))
        history.append(row)
        if row["validation_loss"] < best_validation:
            best_validation = row["validation_loss"]
            torch.save(model.cpu().state_dict(), checkpoint_path)
            model.to(device)
        (args.output / "training-history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")
        save_loss_plot(history, args.output / "training-loss.png")
        print(json.dumps(row), flush=True)

    checkpoint_sha = hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()
    split_path = args.output / "patient-splits.json"
    split_path.write_text(json.dumps({
        "seed": args.seed,
        "patients": {name: sorted(ids) for name, ids in groups.items()},
        "samples": [{key: item[key] for key in ("annotation_id", "patient_group_id", "split")}
                    for item in samples],
    }, indent=2), encoding="utf-8")
    model_manifest = {
        "architecture": "echo-unet5",
        "checkpoint": checkpoint_path.name,
        "checkpoint_sha256": checkpoint_sha,
        "input_size": args.image_size,
        "normalization": "grayscale float32 [0,1], aspect-preserving letterbox",
        "class_mapping": CLASS_MAPPING,
        "class_mapping_verified": True,
        "class_mapping_source": manifest.get("mapping_provenance", "Reviewed named FOCUS contours, schema version 1"),
        "dataset": manifest["dataset"],
        "dataset_provenance": {key: manifest[key] for key in ("dataset", "license", "usage_permission",
                                                              "source_url", "mapping_provenance", "patient_grouping") if key in manifest},
        "dataset_sha256": dataset_hash,
        "patient_split_sha256": sha256_file(split_path),
        "approved_annotation_ids": [item["annotation_id"] for item in samples],
        "patient_split_file": split_path.name,
        "independent_test_evaluation": None,
        "inference_enabled": False,
        "research_only": True,
    }
    (args.output / "model-manifest.json").write_text(json.dumps(model_manifest, indent=2), encoding="utf-8")
    return model_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="Unzipped chamber-training export directory")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--image-size", type=int, default=384)
    parser.add_argument("--learning-rate", type=float, default=0.0005)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--device", choices=("auto", "cpu", "mps", "cuda"), default="auto")
    args = parser.parse_args()
    if args.epochs < 1 or args.batch_size < 1 or args.learning_rate <= 0:
        parser.error("epochs, batch-size and learning-rate must be positive")
    train(args)


if __name__ == "__main__":
    main()
