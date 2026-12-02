"""Link FOCUS scans to FETAL_PLANES_DB using exact decoded grayscale pixels.

This script never guesses patient identifiers. A FOCUS image receives a source
patient group only when it has exactly one pixel-identical source image and the
source metadata contains exactly one non-empty patient identifier.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from .dataset_validation import pixel_digest


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}


def decoded_image_hash(path):
    """Hash image dimensions and decoded 8-bit grayscale pixels, not file bytes."""
    if isinstance(path, Image.Image):
        pixels = np.asarray(path.convert("L"), dtype=np.uint8)
    else:
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("L"), dtype=np.uint8)
    # Reuse the same canonical pixel definition used by Echo AI dataset checks.
    return pixel_digest(Image.fromarray(pixels, mode="L"))


def read_source_metadata(planes_root):
    """Read the official semicolon metadata and normalize its column names."""
    root = Path(planes_root)
    csv_path = root / "FETAL_PLANES_DB_data.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(f"Missing source metadata: {csv_path}")
    frame = pd.read_csv(csv_path, sep=";", dtype=str).fillna("")
    frame.columns = [str(name).strip() for name in frame.columns]
    required = {"Image_name", "Patient_num"}
    if not required.issubset(frame.columns):
        raise ValueError("Source metadata must contain Image_name and Patient_num")
    frame["Image_name"] = frame["Image_name"].astype(str).str.strip().str.removesuffix(".png")
    frame["Patient_num"] = frame["Patient_num"].astype(str).str.strip()
    return frame


def _metadata_image_path(image_root, image_name):
    for suffix in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"):
        candidate = Path(image_root) / f"{image_name}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def index_source_images(planes_root, metadata):
    """Index source rows by exact decoded image pixels; preserve duplicate rows."""
    image_root = Path(planes_root) / "Images"
    if not image_root.is_dir():
        raise FileNotFoundError(f"Missing source image directory: {image_root}")
    index = {}
    missing = []
    for _, row in metadata.iterrows():
        name = str(row["Image_name"]).strip()
        path = _metadata_image_path(image_root, name)
        if not name or path is None:
            missing.append(name)
            continue
        record = {
            "image_name": name,
            "patient_id": str(row["Patient_num"]).strip(),
            "plane": str(row.get("Plane", "")).strip(),
            "brain_plane": str(row.get("Brain_plane", "")).strip(),
            "operator": str(row.get("Operator", "")).strip(),
            "ultrasound_machine": str(row.get("US_Machine", "")).strip(),
            "published_split": str(row.get("Train", "")).strip(),
            "source_path": str(path),
            "pixel_sha256": decoded_image_hash(path),
        }
        index.setdefault(record["pixel_sha256"], []).append(record)
    return index, missing


def focus_image_rows(focus_root):
    """List original FOCUS source images in their published split folders."""
    root = Path(focus_root)
    rows = []
    for split in ("training", "validation", "testing"):
        image_root = root / split / "images"
        for path in sorted(image_root.iterdir()) if image_root.is_dir() else ():
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                rows.append({
                    "focus_image_path": str(path),
                    "focus_image_name": path.name,
                    "focus_split": split,
                    "pixel_sha256": decoded_image_hash(path),
                })
    return rows


def link_rows(focus_rows, source_index):
    """Classify each FOCUS row and set patient_id only for unique exact matches."""
    output = []
    for row in focus_rows:
        candidates = source_index.get(row["pixel_sha256"], [])
        result = {**row, "source_image_name": "", "patient_id": "", "plane": "",
                  "source_split": "", "match_status": "unmatched",
                  "candidate_source_count": len(candidates)}
        if len(candidates) == 1:
            source = candidates[0]
            patient = source["patient_id"]
            if patient:
                result.update({"source_image_name": source["image_name"],
                               "patient_id": patient, "plane": source["plane"],
                               "source_split": source["published_split"],
                               "match_status": "matched_unique"})
            else:
                result["match_status"] = "ambiguous_missing_source_patient_id"
        elif len(candidates) > 1:
            result["match_status"] = "ambiguous_multiple_source_images"
        output.append(result)
    return pd.DataFrame(output)


def build_linkage_report(focus_root, planes_root):
    metadata = read_source_metadata(planes_root)
    source_index, missing_source_images = index_source_images(planes_root, metadata)
    frame = link_rows(focus_image_rows(focus_root), source_index)
    counts = frame["match_status"].value_counts().to_dict() if not frame.empty else {}
    report = {
        "method": "Exact SHA-256 of decoded grayscale pixels, including array shape",
        "focus_root": str(Path(focus_root).expanduser().resolve()),
        "source_dataset": "FETAL_PLANES_DB",
        "source_root": str(Path(planes_root).expanduser().resolve()),
        "source_metadata_rows": int(len(metadata)),
        "source_images_hashed": int(sum(len(rows) for rows in source_index.values())),
        "source_metadata_images_missing_from_archive": int(len(missing_source_images)),
        "focus_images_checked": int(len(frame)),
        "matched_unique": int(counts.get("matched_unique", 0)),
        "unmatched": int(counts.get("unmatched", 0)),
        "ambiguous": int(sum(value for key, value in counts.items() if key.startswith("ambiguous_"))),
        "match_status_counts": counts,
        "patient_ids_assigned_only_for_unique_exact_source_matches": True,
        "limitations": [
            "Pixel hashing detects exact decoded pixel matches only; resaved, resized, cropped or enhanced copies will not match.",
            "A unique image match establishes the source dataset's patient grouping for that scan, not independent clinical identity.",
            "FETAL_PLANES_DB anatomical labels are broad screening planes; a thorax label does not verify a specific cardiac view.",
        ],
    }
    return frame, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--focus-root", type=Path,
                        default=Path.home() / "echo-ai-models/FOCUS-dataset")
    parser.add_argument("--planes-root", type=Path, required=True,
                        help="Extracted FETAL_PLANES_DB directory with Images/ and metadata CSV")
    parser.add_argument("--report-prefix", type=Path,
                        default=Path.home() / "echo-ai-models/focus-fetal-planes-linkage")
    args = parser.parse_args()

    frame, report = build_linkage_report(args.focus_root, args.planes_root)
    prefix = args.report_prefix.expanduser()
    prefix.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(prefix.with_suffix(".csv"), index=False)
    prefix.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
