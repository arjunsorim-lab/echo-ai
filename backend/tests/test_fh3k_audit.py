import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from fetal_ai.research.audit_fh3k import audit


class FH3KAuditTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name) / "dataset"
        (self.root / "Labels").mkdir(parents=True)
        (self.root / "images").mkdir()

    def write_annotation(self, view, name, content=None):
        path = self.root / "Labels" / view / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            content if content is not None else json.dumps(
                {"shapes": [{"label": "PA", "points": [[1, 1], [4, 4]]}]}
            ),
            encoding="utf-8",
        )
        return path

    def write_image(self, view, name, pixels=None):
        path = self.root / "images" / view / name
        path.parent.mkdir(parents=True, exist_ok=True)
        pixels = pixels if pixels is not None else np.full((8, 8), 42, dtype=np.uint8)
        Image.fromarray(pixels).save(path)
        return path

    def test_audits_duplicate_annotations_and_cross_view_images(self):
        annotation = json.dumps({"shapes": [{"label": "PA", "points": [[1, 1], [4, 4]]}]})
        self.write_annotation("4CH-Labels", "a.json", annotation)
        self.write_annotation("LVOT-Labels", "a.json", annotation)
        self.write_image("4CH-images", "a.png")
        self.write_image("LVOT-images", "b.png")

        report = audit(self.root)

        self.assertEqual(report["image_file_count"], 2)
        self.assertEqual(report["unique_grayscale_images"], 1)
        self.assertEqual(report["annotation_file_count"], 2)
        self.assertEqual(report["unique_annotation_files"], 1)
        self.assertEqual(report["annotation_hash_multiplicity"], {"2": 1})
        self.assertEqual(report["annotation_labels_by_directory"]["4CH-Labels"], {"PA": 1})
        self.assertEqual(report["cross_view_duplicate_groups"], {"4CH-images|LVOT-images": 1})

    def test_requires_dataset_labels_and_images_directories(self):
        with self.assertRaisesRegex(ValueError, "Dataset root directory not found"):
            audit(self.root / "missing")

        (self.root / "Labels").rmdir()
        with self.assertRaisesRegex(ValueError, "Labels directory not found"):
            audit(self.root)

        (self.root / "Labels").mkdir()
        (self.root / "images").rmdir()
        with self.assertRaisesRegex(ValueError, "Images directory not found"):
            audit(self.root)

    def test_rejects_malformed_annotation_json_and_shapes(self):
        self.write_annotation("4CH-Labels", "bad.json", "{")
        self.write_image("4CH-images", "a.png")
        with self.assertRaisesRegex(ValueError, "Cannot read annotation JSON"):
            audit(self.root)

        (self.root / "Labels" / "4CH-Labels" / "bad.json").unlink()
        self.write_annotation("4CH-Labels", "bad.json", json.dumps({"shapes": [{"label": ""}]}))
        with self.assertRaisesRegex(ValueError, "has no valid label"):
            audit(self.root)

        (self.root / "Labels" / "4CH-Labels" / "bad.json").unlink()
        self.write_annotation(
            "4CH-Labels",
            "bad.json",
            json.dumps({"shapes": [{"label": "PA", "points": [[1, float("nan")]]}]}),
        )
        with self.assertRaisesRegex(ValueError, "has invalid coordinate points"):
            audit(self.root)

    def test_rejects_missing_annotations_and_unsupported_or_corrupt_images(self):
        self.write_image("4CH-images", "a.png")
        with self.assertRaisesRegex(ValueError, "No annotation JSON files"):
            audit(self.root)

        self.write_annotation("4CH-Labels", "a.json")
        jpeg = self.root / "images" / "4CH-images" / "a.jpg"
        jpeg.write_bytes(b"not a supported file")
        with self.assertRaisesRegex(ValueError, "Unsupported image format \\.jpg"):
            audit(self.root)

        jpeg.unlink()
        (self.root / "images" / "4CH-images" / "a.png").write_bytes(b"not a PNG")
        with self.assertRaisesRegex(ValueError, "Cannot read PNG image"):
            audit(self.root)


if __name__ == "__main__":
    unittest.main()
