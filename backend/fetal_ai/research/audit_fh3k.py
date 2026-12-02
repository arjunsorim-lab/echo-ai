"""Audit the public FH-3K release without copying patient images into outputs."""

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from fetal_ai.dataset_validation import pixel_digest


SOURCE = "https://github.com/1024Strawberries/FH-3K/releases/tag/FH-3K-V1"
SUPPORTED_IMAGE_SUFFIXES = {".png"}


def _require_directory(path, description):
    if not path.is_dir():
        raise ValueError(f"{description} directory not found: {path}")


def _read_annotations(labels_root):
    paths = sorted(labels_root.rglob("*.json"))
    if not paths:
        raise ValueError(f"No annotation JSON files found under: {labels_root}")

    hashes = Counter()
    classes = defaultdict(Counter)
    for path in paths:
        try:
            content = path.read_bytes()
            annotation = json.loads(content)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read annotation JSON {path}: {exc}") from exc

        if not isinstance(annotation, dict) or not isinstance(annotation.get("shapes"), list):
            raise ValueError(f"Annotation must contain a shapes list: {path}")

        for index, shape in enumerate(annotation["shapes"]):
            label = shape.get("label") if isinstance(shape, dict) else None
            if not isinstance(label, str) or not label.strip():
                raise ValueError(f"Annotation shape {index} has no valid label: {path}")
            points = shape.get("points")
            if not isinstance(points, list) or not points:
                raise ValueError(f"Annotation shape {index} has no coordinate points: {path}")
            for point in points:
                if (not isinstance(point, list) or len(point) != 2
                        or any(isinstance(value, bool) or not isinstance(value, (int, float))
                               or not math.isfinite(value) for value in point)):
                    raise ValueError(f"Annotation shape {index} has invalid coordinate points: {path}")
            classes[path.relative_to(labels_root).parts[0]].update([label])

        hashes[hashlib.sha256(content).hexdigest()] += 1

    return hashes, {directory: dict(counts) for directory, counts in sorted(classes.items())}


def _read_images(images_root):
    paths = sorted(path for path in images_root.rglob("*") if path.is_file())
    if not paths:
        raise ValueError(f"No image files found under: {images_root}")

    images = defaultdict(list)
    for path in paths:
        if path.suffix.lower() not in SUPPORTED_IMAGE_SUFFIXES:
            raise ValueError(
                f"Unsupported image format {path.suffix or '(no extension)'} at {path}; "
                "FH-3K audit currently accepts PNG files only"
            )
        try:
            with Image.open(path) as image:
                if image.format != "PNG":
                    raise ValueError(f"File is not a PNG image: {path}")
                digest = pixel_digest(image)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Cannot read PNG image {path}: {exc}") from exc
        images[digest].append(path)
    return images


def audit(root):
    root = Path(root)
    _require_directory(root, "Dataset root")
    labels_root = root / "Labels"
    images_root = root / "images"
    _require_directory(labels_root, "Labels")
    _require_directory(images_root, "Images")

    labels, classes = _read_annotations(labels_root)
    images = _read_images(images_root)

    cross_view_duplicates = Counter()
    for paths in images.values():
        views = {
            path.relative_to(images_root).parts[0]
            for path in paths
            if len(path.relative_to(images_root).parts) > 1
        }
        if len(views) > 1:
            cross_view_duplicates["|".join(sorted(views))] += 1

    return {
        "source": SOURCE,
        "image_file_count": sum(len(paths) for paths in images.values()),
        "unique_grayscale_images": len(images),
        "annotation_file_count": sum(labels.values()),
        "unique_annotation_files": len(labels),
        "annotation_hash_multiplicity": {
            str(count): groups for count, groups in sorted(Counter(labels.values()).items())
        },
        "annotation_labels_by_directory": classes,
        "cross_view_duplicate_groups": dict(sorted(cross_view_duplicates.items())),
        "chamber_training_eligible": False,
        "landmark_training_eligible": False,
        "patient_grouping_verified": False,
        "note": "Only these released archives were audited; this does not assess the unreleased full dataset.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = audit(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
