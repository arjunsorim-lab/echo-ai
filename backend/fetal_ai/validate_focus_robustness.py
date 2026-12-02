"""Compare FOCUS preprocessing variants on the existing labelled test split.

This is a technical robustness audit, not a new independent or clinical
validation. The active checkpoint and source annotations are never modified.
"""

import argparse
import hashlib
import json
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

from .focus_preprocess import focus_canvas, remove_margin_text
from .image_processing import normalise
from .inference import load_focus


DEFAULT_VARIANTS = (
    "production_letterbox",
    "letterbox_256",
    "letterbox_512",
    "stretch_384",
    "zscore_letterbox_384",
    "png_roundtrip",
    "jpeg_q95",
    "jpeg_q80",
)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare_variant(pixels, name, *, production_size=384):
    """Build a model tensor with the requested resize/format/normalisation."""
    source = np.asarray(pixels, dtype=np.float32)
    if source.ndim != 2 or not source.size or not np.isfinite(source).all():
        raise ValueError("Expected a finite grayscale image")
    size = production_size
    work = source
    if name == "png_roundtrip":
        buffer = BytesIO()
        Image.fromarray(np.clip(work, 0, 255).astype(np.uint8)).save(buffer, format="PNG")
        with Image.open(BytesIO(buffer.getvalue())) as encoded:
            work = np.asarray(encoded.convert("L"), dtype=np.float32)
    elif name in {"jpeg_q95", "jpeg_q80"}:
        quality = 95 if name == "jpeg_q95" else 80
        buffer = BytesIO()
        Image.fromarray(np.clip(work, 0, 255).astype(np.uint8)).save(
            buffer, format="JPEG", quality=quality, subsampling=0
        )
        with Image.open(BytesIO(buffer.getvalue())) as encoded:
            work = np.asarray(encoded.convert("L"), dtype=np.float32)

    if name in {"production_letterbox", "png_roundtrip", "jpeg_q95", "jpeg_q80"}:
        return focus_canvas(work, size=production_size)
    if name == "letterbox_256":
        return focus_canvas(work, size=256)
    if name == "letterbox_512":
        return focus_canvas(work, size=512)
    if name == "stretch_384":
        canvas = np.asarray(Image.fromarray(normalise(work)).resize(
            (production_size, production_size), Image.Resampling.BILINEAR
        ), dtype=np.float32)
        return canvas, (0, 0, production_size, production_size)
    if name == "zscore_letterbox_384":
        scale = production_size / max(work.shape)
        width = max(1, round(work.shape[1] * scale))
        height = max(1, round(work.shape[0] * scale))
        left = (production_size - width) // 2
        top = (production_size - height) // 2
        mean, std = float(work.mean()), float(work.std())
        zscore = (work - mean) / max(std, 1e-6)
        resized = np.asarray(Image.fromarray(zscore.astype(np.float32)).resize(
            (width, height), Image.Resampling.BILINEAR
        ), dtype=np.float32)
        canvas = np.zeros((production_size, production_size), dtype=np.float32)
        canvas[top:top + height, left:left + width] = resized
        return canvas, (left, top, width, height)
    raise ValueError(f"Unsupported preprocessing variant: {name}")


def restore_mask(mask, bounds, source_size):
    """Use the same floor-index inverse transform as production FOCUS inference."""
    left, top, width, height = bounds
    source_width, source_height = source_size
    model_mask = np.asarray(mask, dtype=np.uint8)
    cropped = model_mask[top:top + height, left:left + width]
    rows = np.arange(source_height) * height // source_height
    columns = np.arange(source_width) * width // source_width
    return cropped[rows[:, None], columns] != 0


def prediction_quality(heart, thorax):
    """Mirror the production FOCUS geometry gates for area-ratio eligibility."""
    flags = []
    heart_count = int(np.count_nonzero(heart))
    thorax_count = int(np.count_nonzero(thorax))
    if heart_count == 0 or thorax_count == 0:
        flags.append("A predicted mask is empty.")
    if heart_count >= thorax_count:
        flags.append("Predicted cardiac area is not smaller than thoracic area.")
    if heart_count and np.any(heart & ~thorax):
        flags.append("Predicted cardiac mask is outside the thoracic mask.")
    for mask in (heart, thorax):
        if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
            flags.append("A predicted mask touches the image edge.")
            break
    return {"eligible": not flags, "flags": flags}


def mask_scores(prediction, truth):
    intersection = int(np.count_nonzero(prediction & truth))
    total = int(np.count_nonzero(prediction) + np.count_nonzero(truth))
    union = int(np.count_nonzero(prediction | truth))
    return (2 * intersection / total if total else 1.0,
            intersection / union if union else 1.0)


def sample_paths(dataset_root, split="testing"):
    root = Path(dataset_root) / split
    image_root = root / "images"
    mask_root = root / "annfiles_mask"
    samples = []
    for image_path in sorted(image_root.glob("*.png")):
        sample_id = image_path.stem
        cardiac_path = mask_root / f"{sample_id}-cardiac.png"
        thorax_path = mask_root / f"{sample_id}-thorax.png"
        if not cardiac_path.is_file() or not thorax_path.is_file():
            raise FileNotFoundError(f"Missing paired masks for FOCUS {split} image {sample_id}")
        samples.append((sample_id, image_path, cardiac_path, thorax_path))
    if not samples:
        raise ValueError(f"No FOCUS image/mask pairs found in split {split}")
    return samples


def _read_gray(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("L"), dtype=np.float32)


def _predict(model, canvas, bounds, source_size):
    import torch

    # A writable owned buffer avoids undefined behavior with read-only PIL arrays.
    tensor = torch.from_numpy(np.array(canvas, dtype=np.float32, copy=True, order="C"))[None, None]
    with torch.inference_mode():
        logits = model(tensor)[0]
        if logits.ndim != 3 or logits.shape[0] != 2 or tuple(logits.shape[1:]) != canvas.shape:
            raise ValueError(f"Unexpected FOCUS output shape {tuple(logits.shape)}")
        if not torch.isfinite(logits).all():
            raise ValueError("Nonfinite FOCUS model output")
        masks = (logits.sigmoid() >= 0.5).cpu().numpy()
    heart = restore_mask(masks[0], bounds, source_size)
    thorax = restore_mask(masks[1], bounds, source_size)
    return heart, thorax


def evaluate(dataset_root, manifest_path, output_dir, *, split="testing", variants=DEFAULT_VARIANTS):
    """Run all variants on actual paired source images and masks."""
    import torch

    manifest_path = Path(manifest_path).expanduser().resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    checkpoint_path = manifest_path.parent / manifest["weights"]
    checkpoint_sha = sha256_file(checkpoint_path)
    if checkpoint_sha != manifest.get("sha256"):
        raise ValueError("FOCUS checkpoint checksum does not match its manifest")
    if manifest.get("architecture") != "focus-v2":
        raise ValueError("This audit only supports the configured FOCUS v2-based checkpoint")
    model, loaded_manifest = load_focus(str(manifest_path), f"robustness:{checkpoint_sha}")
    if loaded_manifest.get("sha256") != checkpoint_sha:
        raise ValueError("Loaded FOCUS checkpoint differs from the selected manifest")
    torch.set_num_threads(min(2, torch.get_num_threads()))

    output_dir = Path(output_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    cases = []
    aggregate = {name: {key: [] for key in (
        "heart_dice", "heart_iou", "thorax_dice", "thorax_iou", "ratio_error_pp",
        "mask_difference_fraction_vs_production", "qc_valid",
    )} for name in variants}
    first_case_artifacts = None
    production_masks = {}

    for sample_id, image_path, heart_path, thorax_path in sample_paths(dataset_root, split):
        image = _read_gray(image_path)
        heart_truth = _read_gray(heart_path) != 0
        thorax_truth = _read_gray(thorax_path) != 0
        if image.shape != heart_truth.shape or image.shape != thorax_truth.shape:
            raise ValueError(f"FOCUS image/mask geometry mismatch for {sample_id}")
        if not 0 < np.count_nonzero(heart_truth) < np.count_nonzero(thorax_truth):
            raise ValueError(f"FOCUS reference mask containment/area is invalid for {sample_id}")

        cleaned, cleanup = remove_margin_text(image)
        variant_results = {}
        prediction_masks = {}
        for name in variants:
            canvas, bounds = prepare_variant(cleaned, name)
            heart, thorax = _predict(model, canvas, bounds, (image.shape[1], image.shape[0]))
            if name == "production_letterbox":
                production_masks[sample_id] = (heart.copy(), thorax.copy())
            qc = prediction_quality(heart, thorax)
            heart_dice, heart_iou = mask_scores(heart, heart_truth)
            thorax_dice, thorax_iou = mask_scores(thorax, thorax_truth)
            reference_ratio = np.count_nonzero(heart_truth) / np.count_nonzero(thorax_truth)
            predicted_ratio = np.count_nonzero(heart) / max(1, np.count_nonzero(thorax))
            ratio_error_pp = abs(predicted_ratio - reference_ratio) * 100 if qc["eligible"] else None
            variant_results[name] = {
                "input_shape": [1, 1, int(canvas.shape[0]), int(canvas.shape[1])],
                "heart_dice": heart_dice, "heart_iou": heart_iou,
                "thorax_dice": thorax_dice, "thorax_iou": thorax_iou,
                "reference_ratio_percent": float(reference_ratio * 100),
                "predicted_ratio_percent": float(predicted_ratio * 100),
                "ratio_error_pp_if_quality_gates_pass": ratio_error_pp,
                "quality_control": qc,
                "mask_cleanup": cleanup.get("method"),
            }
            aggregate[name]["heart_dice"].append(heart_dice)
            aggregate[name]["heart_iou"].append(heart_iou)
            aggregate[name]["thorax_dice"].append(thorax_dice)
            aggregate[name]["thorax_iou"].append(thorax_iou)
            aggregate[name]["qc_valid"].append(bool(qc["eligible"]))
            if ratio_error_pp is not None:
                aggregate[name]["ratio_error_pp"].append(ratio_error_pp)
            variant_results[name]["_masks"] = (heart, thorax)
            prediction_masks[name] = (heart.copy(), thorax.copy())

        for name, result in variant_results.items():
            if name == "production_letterbox":
                result["mask_difference_fraction_vs_production"] = 0.0
                aggregate[name]["mask_difference_fraction_vs_production"].append(0.0)
                continue
            ref_heart, ref_thorax = production_masks[sample_id]
            heart, thorax = result.pop("_masks")
            changed = np.count_nonzero(heart != ref_heart) + np.count_nonzero(thorax != ref_thorax)
            fraction = float(changed / (2 * heart.size))
            result["mask_difference_fraction_vs_production"] = fraction
            aggregate[name]["mask_difference_fraction_vs_production"].append(fraction)
        # The baseline's private masks are not serialized.
        variant_results["production_letterbox"].pop("_masks", None)
        cases.append({"sample_id": sample_id, "variants": variant_results})

        if first_case_artifacts is None:
            first_case_artifacts = {"image": image_path, "heart_truth": heart_truth,
                                    "thorax_truth": thorax_truth,
                                    "prediction_masks": prediction_masks,
                                    "results": variant_results}

    summary = {}
    for name, metrics in aggregate.items():
        summary[name] = {
            "attempted": len(metrics["heart_dice"]),
            "quality_eligible_ratio_cases": len(metrics["ratio_error_pp"]),
            "quality_coverage": float(np.mean(metrics["qc_valid"])) if metrics["qc_valid"] else 0.0,
            "heart_dice_mean": float(np.mean(metrics["heart_dice"])),
            "heart_iou_mean": float(np.mean(metrics["heart_iou"])),
            "thorax_dice_mean": float(np.mean(metrics["thorax_dice"])),
            "thorax_iou_mean": float(np.mean(metrics["thorax_iou"])),
            "ratio_mae_percentage_points_on_quality_eligible_cases": (
                float(np.mean(metrics["ratio_error_pp"])) if metrics["ratio_error_pp"] else None
            ),
            "mean_mask_difference_fraction_vs_production": (
                float(np.mean(metrics["mask_difference_fraction_vs_production"]))
                if metrics["mask_difference_fraction_vs_production"] else 0.0
            ),
        }

    report = {
        "title": "FOCUS preprocessing robustness audit",
        "status": "Research software experiment; not independent or clinical validation",
        "dataset": "FOCUS official test partition already used in prior local checkpoint evaluation",
        "dataset_source": "https://zenodo.org/records/14597550",
        "split": split,
        "dataset_image_count": len(cases),
        "checkpoint": str(checkpoint_path),
        "checkpoint_sha256": checkpoint_sha,
        "manifest_input_size": int(manifest["input_size"]),
        "preprocessing_variants": list(variants),
        "variant_summary": summary,
        "cases": cases,
        "interpretation_limits": [
            "The test split is the checkpoint's existing FOCUS evaluation cohort, not new external data.",
            "Resizing, normalization and JPEG variants are input perturbations; they do not establish clinical accuracy.",
            "Ratio error is reported only when the existing edge, containment and nonempty-mask checks pass.",
        ],
    }
    (output_dir / "focus-robustness.json").write_text(json.dumps(report, indent=2) + "\n")
    _save_first_case(first_case_artifacts, output_dir)
    _save_graph(summary, output_dir)
    return report


def _save_first_case(artifacts, output_dir):
    if not artifacts:
        return
    output_dir = Path(output_dir)
    from PIL import ImageDraw

    with Image.open(artifacts["image"]) as source:
        original = source.convert("RGB")
    entries = [("Original", None), ("Reference masks", "truth")] + [
        (name.replace("_", " "), name)
        for name in ("production_letterbox", "letterbox_256", "letterbox_512",
                     "stretch_384", "zscore_letterbox_384", "png_roundtrip",
                     "jpeg_q95", "jpeg_q80")
    ]
    cell_width, cell_height = 320, 240
    sheet = Image.new("RGB", (cell_width * 3, cell_height * 4), "white")
    draw = ImageDraw.Draw(sheet)
    for index, (label, variant) in enumerate(entries):
        column, row = index % 3, index // 3
        left, top = column * cell_width, row * cell_height
        draw.text((left + 8, top + 5), label, fill="black")
        frame = original.copy()
        if variant == "truth":
            masks = (artifacts["thorax_truth"], artifacts["heart_truth"])
        elif variant is not None:
            masks = artifacts["prediction_masks"].get(variant)
        else:
            masks = None
        if masks:
            thorax, heart = masks
            pixels = np.asarray(frame).copy()
            pixels[thorax] = (0.55 * pixels[thorax] + 0.45 * np.array([22, 184, 223])).astype(np.uint8)
            pixels[heart] = (0.45 * pixels[heart] + 0.55 * np.array([255, 160, 50])).astype(np.uint8)
            frame = Image.fromarray(pixels)
        frame.thumbnail((cell_width - 16, cell_height - 38), Image.Resampling.NEAREST)
        sheet.paste(frame, (left + (cell_width - frame.width) // 2,
                            top + 30 + (cell_height - 38 - frame.height) // 2))
    sheet.save(output_dir / "focus-robustness-overlays.png")


def _save_graph(summary, output_dir):
    output_dir = Path(output_dir)
    names = list(summary)
    width, row_height, left_pad = 1160, 54, 240
    top, bottom = 92, 64
    height = top + len(names) * row_height + bottom
    panel_width, gap = 250, 60
    starts = [left_pad, left_pad + panel_width + gap, left_pad + 2 * (panel_width + gap)]
    titles = ["Heart / thorax Dice (0–1)", "QC-eligible coverage (0–1)",
              "Ratio MAE (percentage points)"]
    ratio_values = [row["ratio_mae_percentage_points_on_quality_eligible_cases"]
                    for row in summary.values() if row["ratio_mae_percentage_points_on_quality_eligible_cases"] is not None]
    maxima = [1.0, 1.0, max(1.0, max(ratio_values, default=1.0))]
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<style>text{font-family:Arial,sans-serif;fill:#1e293b}.title{font-size:22px;font-weight:bold}.head{font-size:15px;font-weight:bold}.label{font-size:12px}.small{font-size:11px}</style>',
           '<text x="24" y="34" class="title">FOCUS preprocessing sensitivity — existing test split</text>']
    for column, title in enumerate(titles):
        start = starts[column]
        svg.append(f'<text x="{start}" y="68" class="head">{title}</text>')
        for tick in range(6):
            value = maxima[column] * tick / 5
            x = start + panel_width * tick / 5
            svg.append(f'<line x1="{x:.1f}" y1="84" x2="{x:.1f}" y2="{top + len(names) * row_height}" stroke="#e2e8f0"/>')
            svg.append(f'<text x="{x:.1f}" y="{top + len(names) * row_height + 18}" text-anchor="middle" class="small">{value:.1f}</text>')
    for index, (name, row) in enumerate(summary.items()):
        y = top + index * row_height
        svg.append(f'<text x="{left_pad - 10}" y="{y + 21}" text-anchor="end" class="label">{name.replace("_", " ")}</text>')
        for offset, (value, color) in enumerate(((row["heart_dice_mean"], "#0f766e"),
                                                  (row["thorax_dice_mean"], "#4584c5"))):
            svg.append(f'<rect x="{starts[0]}" y="{y + 3 + offset * 15}" width="{panel_width * value / maxima[0]:.1f}" height="10" fill="{color}"/>')
        coverage = row["quality_coverage"]
        svg.append(f'<rect x="{starts[1]}" y="{y + 10}" width="{panel_width * coverage / maxima[1]:.1f}" height="14" fill="#439d82"/>')
        ratio = row["ratio_mae_percentage_points_on_quality_eligible_cases"]
        if ratio is None:
            svg.append(f'<text x="{starts[2]}" y="{y + 22}" class="small">No QC-eligible cases</text>')
        else:
            bar_width = panel_width * ratio / maxima[2]
            svg.append(f'<rect x="{starts[2]}" y="{y + 10}" width="{bar_width:.1f}" height="14" fill="#e57373"/>')
            svg.append(f'<text x="{starts[2] + bar_width + 5:.1f}" y="{y + 22}" class="small">{ratio:.2f}</text>')
    svg.append('</svg>')
    (output_dir / "focus-robustness-summary.svg").write_text("\n".join(svg), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path,
                        default=Path.home() / "echo-ai-models/FOCUS-dataset")
    parser.add_argument("--manifest", type=Path,
                        default=Path.home() / "echo-ai-models/focus-v3-384/manifest.json")
    parser.add_argument("--output-dir", type=Path,
                        default=Path.home() / "echo-ai-models/focus-v3-384/robustness")
    parser.add_argument("--split", choices=("training", "validation", "testing"), default="testing")
    args = parser.parse_args()
    report = evaluate(args.dataset_root, args.manifest, args.output_dir, split=args.split)
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}, indent=2))


if __name__ == "__main__":
    main()
