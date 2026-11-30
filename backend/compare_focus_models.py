"""Compare the original FOCUS checkpoint with an Echo AI research checkpoint.

The comparison uses the publisher's validation and testing partitions. It does
not change application inference or measurement quality checks.
"""
import argparse
from collections import defaultdict
from io import BytesIO
import importlib.util
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
import torch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))

from fetal_ai.focus_preprocess import focus_canvas
from fetal_ai.segmentation import FocusUNetV2
from fetal_ai.montage import analyse_montage
from validate_fetal_models import qc_masks


def load_official(script_path, checkpoint, device):
    # The author file only needs pyplot to create figures; this evaluator uses Pillow.
    if importlib.util.find_spec("matplotlib") is None:
        import types
        matplotlib = types.ModuleType("matplotlib")
        matplotlib.pyplot = types.ModuleType("matplotlib.pyplot")
        sys.modules["matplotlib"] = matplotlib
        sys.modules["matplotlib.pyplot"] = matplotlib.pyplot
    spec = importlib.util.spec_from_file_location("focus_author_program", script_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load author program: {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.DEVICE = str(device)
    model = module.load_model(str(checkpoint))
    return module, model


def load_candidate(checkpoint, device):
    model = FocusUNetV2().to(device)
    weights = torch.load(checkpoint, map_location=device, weights_only=True)
    model.load_state_dict(weights)
    model.eval()
    return model


def candidate_predict(model, image, size, device):
    pixels = np.asarray(image.convert("L"), dtype=np.uint8)
    canvas, (left, top, width, height) = focus_canvas(pixels, size=size)
    tensor = torch.from_numpy(canvas[None, None]).to(device)
    with torch.inference_mode():
        labels = model(tensor).sigmoid()[0].cpu().numpy() >= 0.5
    restored = []
    for channel in labels:
        unpadded = channel[top:top + height, left:left + width].astype(np.uint8) * 255
        source_mask = Image.fromarray(unpadded).resize(image.size, Image.Resampling.NEAREST)
        restored.append(np.asarray(source_mask) > 127)
    return restored


def binary_scores(prediction, truth):
    prediction = np.asarray(prediction, dtype=bool)
    truth = np.asarray(truth, dtype=bool)
    if prediction.shape != truth.shape:
        raise ValueError(f"Mask geometry mismatch: {prediction.shape} vs {truth.shape}")
    intersection = int(np.count_nonzero(prediction & truth))
    pred_count = int(np.count_nonzero(prediction))
    truth_count = int(np.count_nonzero(truth))
    union = pred_count + truth_count - intersection
    return {
        "dice": 2 * intersection / max(1, pred_count + truth_count),
        "iou": intersection / max(1, union),
        "predicted_pixels": pred_count,
        "truth_pixels": truth_count,
    }


def ratio_percent(heart, thorax):
    heart_area = int(np.count_nonzero(heart))
    thorax_area = int(np.count_nonzero(thorax))
    if not 0 < heart_area < thorax_area:
        return None
    return 100.0 * heart_area / thorax_area


def summarize(values):
    values = np.asarray(values, dtype=float)
    return {
        "n": int(values.size),
        "mean": float(values.mean()) if values.size else None,
        "sample_sd": float(values.std(ddof=1)) if values.size > 1 else None,
    }


def overlay(source, heart, thorax):
    base = np.asarray(source.convert("RGB"), dtype=np.uint8)
    color = np.zeros_like(base)
    color[np.asarray(thorax, dtype=bool)] = (30, 190, 220)
    color[np.asarray(heart, dtype=bool)] = (245, 165, 55)
    return Image.blend(Image.fromarray(base), Image.fromarray(color), 0.42)


def make_comparison_sheet(source, truth_heart, truth_thorax, baseline, candidate, target):
    panels = [
        ("Source", source.convert("RGB")),
        ("FOCUS annotations", overlay(source, truth_heart, truth_thorax)),
        ("Original checkpoint", overlay(source, *baseline)),
        ("Higher-resolution candidate", overlay(source, *candidate)),
    ]
    panel_width, panel_height, label_height = 320, 280, 34
    sheet = Image.new("RGB", (panel_width * len(panels), panel_height + label_height), "white")
    draw = ImageDraw.Draw(sheet)
    for index, (label, image) in enumerate(panels):
        image.thumbnail((panel_width - 8, panel_height - 8), Image.Resampling.BILINEAR)
        x = index * panel_width
        draw.text((x + 8, 8), label, fill="black")
        sheet.paste(image, (x + (panel_width - image.width) // 2,
                            label_height + (panel_height - image.height) // 2))
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target)


def split_members(archive, split):
    return sorted(name for name in archive.namelist()
                  if name.startswith(f"{split}/images/") and name.lower().endswith(".png"))


def evaluate_split(archive, split, official, baseline_model, candidate_model, size, device,
                   output, image_limit):
    per_image = []
    for index, image_name in enumerate(split_members(archive, split)):
        image = Image.open(BytesIO(archive.read(image_name))).convert("L")
        stem = Path(image_name).stem
        mask_root = f"{split}/annfiles_mask/{stem}"
        truth = [
            np.asarray(Image.open(BytesIO(archive.read(f"{mask_root}-cardiac.png"))).convert("L")) > 127,
            np.asarray(Image.open(BytesIO(archive.read(f"{mask_root}-thorax.png"))).convert("L")) > 127,
        ]
        baseline = [np.asarray(mask, dtype=bool) for mask in official.predict(baseline_model, image)]
        candidate = candidate_predict(candidate_model, image, size, device)
        row = {"image_id": stem, "baseline": {}, "candidate": {}}
        for name, predicted in (("baseline", baseline), ("candidate", candidate)):
            row[name]["heart"] = binary_scores(predicted[0], truth[0])
            row[name]["thorax"] = binary_scores(predicted[1], truth[1])
            pred_ratio = ratio_percent(*predicted)
            truth_ratio = ratio_percent(*truth)
            qc = qc_masks(*predicted)
            row[name]["predicted_ratio_percent"] = pred_ratio
            row[name]["reference_ratio_percent"] = truth_ratio
            row[name]["ratio_error_percentage_points"] = (
                abs(pred_ratio - truth_ratio)
                if pred_ratio is not None and truth_ratio is not None else None
            )
            row[name]["ratio_error_if_qc_eligible"] = (
                row[name]["ratio_error_percentage_points"] if qc["eligible"] else None
            )
            row[name]["quality_check"] = qc
        per_image.append(row)

        if index < image_limit:
            make_comparison_sheet(
                image, *truth, baseline, candidate,
                output / split / f"{stem}-comparison.png",
            )

    result = {"n": len(per_image), "baseline": {}, "candidate": {}, "per_image": per_image}
    for model_name in ("baseline", "candidate"):
        for region in ("heart", "thorax"):
            for metric in ("dice", "iou"):
                vals = [row[model_name][region][metric] for row in per_image]
                result[model_name][f"{region}_{metric}"] = summarize(vals)
        raw_errors = [row[model_name]["ratio_error_percentage_points"] for row in per_image]
        valid_errors = [row[model_name]["ratio_error_if_qc_eligible"] for row in per_image
                        if row[model_name]["ratio_error_if_qc_eligible"] is not None]
        result[model_name]["ratio_mae_percentage_points"] = summarize(
            [value for value in raw_errors if value is not None]
        )
        result[model_name]["ratio_mae_qc_eligible_percentage_points"] = summarize(valid_errors)
    return result


def evaluate_upload(image_path, official, baseline_model, candidate_model, size, device, output,
                    confirmed_panel_id=None, confirmed_bounds=None):
    image = Image.open(image_path).convert("L")
    if confirmed_bounds is not None:
        if confirmed_panel_id is None or len(confirmed_bounds) != 4:
            raise ValueError("A confirmed panel ID and four source-coordinate bounds are required together")
        x, y, width, height = map(int, confirmed_bounds)
        if min(x, y) < 0 or min(width, height) <= 0 or x + width > image.width or y + height > image.height:
            raise ValueError("Confirmed panel coordinates fall outside the uploaded source image")
        panel_id = int(confirmed_panel_id)
        panel_source = "previously user-confirmed panel selection with source-image coordinates"
        source_label = "Four-chamber view (user-confirmed)"
    else:
        analysis = analyse_montage(np.asarray(image))
        matches = [region for region in analysis["regions"] if region.get("view") == "Four-chamber view"]
        if len(matches) != 1:
            raise ValueError(f"Expected one source-labelled four-chamber panel; found {len(matches)}")
        region = matches[0]
        x, y, width, height = region["bounds"]
        panel_id = region["id"]
        panel_source = "source OCR label and montage coordinates"
        source_label = region.get("view")
    panel = image.crop((x, y, x + width, y + height))
    baseline = [np.asarray(mask, dtype=bool) for mask in official.predict(baseline_model, panel)]
    candidate = candidate_predict(candidate_model, panel, size, device)
    output.mkdir(parents=True, exist_ok=True)
    panel.save(output / "uploaded-four-chamber-panel.png")
    # Do not make blank masks look like ground truth for this unlabeled patient upload.
    panel_width, panel_height, label_height = 320, 280, 34
    sheet = Image.new("RGB", (panel_width * 3, panel_height + label_height), "white")
    draw = ImageDraw.Draw(sheet)
    comparisons = [
        ("Uploaded source panel", panel.convert("RGB")),
        ("Original FOCUS checkpoint", overlay(panel, *baseline)),
        ("Higher-resolution candidate", overlay(panel, *candidate)),
    ]
    for index, (label, preview) in enumerate(comparisons):
        preview.thumbnail((panel_width - 8, panel_height - 8), Image.Resampling.BILINEAR)
        offset = index * panel_width
        draw.text((offset + 8, 8), label, fill="black")
        sheet.paste(preview, (offset + (panel_width - preview.width) // 2,
                              label_height + (panel_height - preview.height) // 2))
    sheet.save(output / "uploaded-four-chamber-model-comparison.png")
    for model_name, masks in (("baseline", baseline), ("candidate", candidate)):
        for region_name, mask in zip(("heart", "thorax"), masks):
            Image.fromarray(np.asarray(mask, dtype=np.uint8) * 255).save(
                output / f"uploaded-{model_name}-{region_name}-mask.png"
            )
    return {
        "source": str(image_path),
        "panel_id": panel_id,
        "panel_selection_source": panel_source,
        "source_bounds_xywh": [x, y, width, height],
        "source_label": source_label,
        "baseline": {"heart_pixels": int(np.count_nonzero(baseline[0])),
                     "thorax_pixels": int(np.count_nonzero(baseline[1])),
                     "quality_check": qc_masks(*baseline)},
        "candidate": {"heart_pixels": int(np.count_nonzero(candidate[0])),
                      "thorax_pixels": int(np.count_nonzero(candidate[1])),
                      "quality_check": qc_masks(*candidate)},
        "artifacts": ["uploaded-four-chamber-panel.png", "uploaded-four-chamber-model-comparison.png",
                      "uploaded-baseline-heart-mask.png", "uploaded-baseline-thorax-mask.png",
                      "uploaded-candidate-heart-mask.png", "uploaded-candidate-thorax-mask.png"],
        "note": "No reference masks exist for this upload; these are model outputs, not accuracy measurements.",
    }


def main(args):
    device = torch.device(args.device)
    official, baseline = load_official(args.author_program, args.baseline_checkpoint, device)
    candidate = load_candidate(args.candidate_checkpoint, device)
    output = args.output.expanduser()
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.archive) as archive:
        splits = {
            split: evaluate_split(archive, split, official, baseline, candidate,
                                  args.input_size, device, output, args.visualizations)
            for split in ("validation", "testing")
        }
    report = {
        "baseline_checkpoint": str(args.baseline_checkpoint.expanduser()),
        "candidate_checkpoint": str(args.candidate_checkpoint.expanduser()),
        "candidate_input_size": args.input_size,
        "device": str(device),
        "split_protocol": "FOCUS publisher train/validation/testing patient partitions; candidate selected using validation only",
        "splits": splits,
        "uploaded_image": evaluate_upload(args.uploaded_image.expanduser(), official, baseline,
                                          candidate, args.input_size, device, output / "uploaded-image",
                                          args.confirmed_panel_id, args.confirmed_panel_bounds)
        if args.uploaded_image else None,
    }
    report_path = output / "comparison-report.json"
    report_path.write_text(json.dumps(report, indent=2))
    print(json.dumps({
        "report": str(report_path), "device": str(device),
        "validation": {key: value for key, value in splits["validation"].items() if key != "per_image"},
        "testing": {key: value for key, value in splits["testing"].items() if key != "per_image"},
        "uploaded_image": report["uploaded_image"],
    }, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--author-program", type=Path, required=True)
    parser.add_argument("--baseline-checkpoint", type=Path, required=True)
    parser.add_argument("--candidate-checkpoint", type=Path, required=True)
    parser.add_argument("--input-size", type=int, required=True)
    parser.add_argument("--uploaded-image", type=Path)
    parser.add_argument("--confirmed-panel-id", type=int,
                        help="Explicitly user-confirmed anatomical panel ID for the supplied upload")
    parser.add_argument("--confirmed-panel-bounds", type=int, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="User-confirmed panel coordinates in the original image")
    parser.add_argument("--visualizations", type=int, default=12)
    parser.add_argument("--device", choices=("cpu", "mps", "cuda"), default="mps")
    main(parser.parse_args())
