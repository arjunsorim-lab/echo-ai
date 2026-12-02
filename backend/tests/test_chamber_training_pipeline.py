"""Synthetic software checks for the five-class annotation/training pipeline."""
import json
import hashlib
import tempfile
import unittest
import zipfile
from argparse import Namespace
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch.utils.data import DataLoader

from fetal_ai.chamber_annotations import (
    CLASS_MAPPING, rasterize_chamber_contours, verify_focus_source,
)
from fetal_ai.chamber_segmentation import (
    assess_reviewed_prediction_quality, prepare_reviewed_input,
    restore_reviewed_labels, _load_reviewed_model,
)
from fetal_ai.chamber_training import (
    ChamberMaskDataset, confusion_matrix, load_annotation_manifest,
    multiclass_dice_loss, multiclass_loss, save_loss_plot, scores_from_confusion,
    split_by_patient,
)
from fetal_ai.evaluate_chambers import evaluate, overlay_comparison
from fetal_ai.train_chambers import train


def synthetic_contours():
    return {
        "Left ventricle": [[4, 4], [9, 4], [9, 9], [4, 9]],
        "Right ventricle": [[18, 4], [23, 4], [23, 9], [18, 9]],
        "Left atrium": [[4, 18], [9, 18], [9, 23], [4, 23]],
        "Right atrium": [[18, 18], [23, 18], [23, 23], [18, 23]],
    }


class AnnotationMaskTests(unittest.TestCase):
    def test_named_contours_create_complete_nonoverlapping_mask(self):
        labels = rasterize_chamber_contours(synthetic_contours(), (32, 32), (0, 0, 32, 32))
        self.assertEqual(set(np.unique(labels)), set(range(5)))
        self.assertGreater(np.count_nonzero(labels == 0), 0)
        self.assertEqual(np.count_nonzero(labels == 1), np.count_nonzero(labels == 2))

    def test_overlapping_or_clipped_contours_are_rejected(self):
        contours = synthetic_contours()
        contours["Right ventricle"] = contours["Left ventricle"]
        with self.assertRaisesRegex(ValueError, "overlap"):
            rasterize_chamber_contours(contours, (32, 32), (0, 0, 32, 32))
        clipped = synthetic_contours()
        clipped["Left ventricle"] = [[0, 4], [4, 4], [4, 9], [0, 9]]
        with self.assertRaisesRegex(ValueError, "edge"):
            rasterize_chamber_contours(clipped, (32, 32), (0, 0, 32, 32))

    def test_focus_source_is_verified_against_archive_pixels(self):
        pixels = np.arange(32 * 32, dtype=np.uint8).reshape(32, 32)
        with tempfile.TemporaryDirectory() as folder:
            archive_path = Path(folder) / "focus.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                from io import BytesIO
                output = BytesIO()
                Image.fromarray(pixels).save(output, format="PNG")
                archive.writestr("training/images/001.png", output.getvalue())
            self.assertEqual(verify_focus_source(archive_path, "training/images/001.png", pixels),
                             "training/images/001.png")
            with self.assertRaisesRegex(ValueError, "do not exactly match"):
                verify_focus_source(archive_path, "training/images/001.png", pixels + 1)
            with self.assertRaisesRegex(ValueError, "FOCUS image path"):
                verify_focus_source(archive_path, "../../outside.png", pixels)


class TrainingDataTests(unittest.TestCase):
    def _make_sample(self, folder, index, patient):
        image_name, mask_name = f"images/{index}.png", f"masks/{index}.png"
        (Path(folder) / "images").mkdir(exist_ok=True)
        (Path(folder) / "masks").mkdir(exist_ok=True)
        image = np.full((48, 64), index * 10, dtype=np.uint8)
        labels = np.zeros((48, 64), dtype=np.uint8)
        labels[4:12, 4:12] = 1
        labels[4:12, 20:28] = 2
        labels[20:28, 4:12] = 3
        labels[20:28, 20:28] = 4
        Image.fromarray(image).save(Path(folder) / image_name)
        Image.fromarray(labels).save(Path(folder) / mask_name)
        return {"annotation_id": f"annotation-{index}", "image": image_name, "mask": mask_name,
                "patient_group_id": patient, "review_status": "approved", "reviewer": "test-reviewer",
                "source_dataset": "FOCUS", "source_license": "CC-BY-4.0"}

    def test_dataset_pairing_label_ids_patient_split_and_losses(self):
        with tempfile.TemporaryDirectory() as folder:
            samples = [self._make_sample(folder, i, f"patient-{i}") for i in range(12)]
            manifest = {"format_version": 1, "dataset": "FOCUS", "license": "CC-BY-4.0",
                        "class_mapping": CLASS_MAPPING, "class_mapping_verified": True,
                        "samples": samples}
            path = Path(folder) / "dataset.json"
            path.write_text(json.dumps(manifest))
            mask_path = Path(folder) / samples[0]["mask"]
            with Image.open(mask_path) as image:
                indexed_mask = image.copy()
            indexed_mask.putpalette([10, 40, 200] * 256)
            indexed_mask.save(mask_path)
            loaded = load_annotation_manifest(path)
            item = ChamberMaskDataset(loaded["samples"], folder, 64)[0]
            self.assertEqual(tuple(item["image"].shape), (1, 64, 64))
            self.assertEqual(tuple(item["mask"].shape), (64, 64))
            self.assertEqual(set(torch.unique(item["mask"]).tolist()), set(range(5)))
            batch = next(iter(DataLoader(ChamberMaskDataset(loaded["samples"], folder, 64), batch_size=2)))
            self.assertEqual(tuple(batch["image"].shape), (2, 1, 64, 64))
            self.assertEqual(tuple(batch["mask"].shape), (2, 64, 64))
            splits = split_by_patient(loaded["samples"], seed=9)
            groups = {name: {row["patient_group_id"] for row in splits if row["split"] == name}
                      for name in ("train", "validation", "test")}
            self.assertFalse(groups["train"] & groups["validation"])
            self.assertFalse(groups["train"] & groups["test"])
            self.assertFalse(groups["validation"] & groups["test"])

            logits = torch.randn(2, 5, 16, 16, requires_grad=True)
            masks = torch.randint(0, 5, (2, 16, 16))
            loss = multiclass_loss(logits, masks)
            self.assertTrue(torch.isfinite(loss))
            loss.backward()
            self.assertIsNotNone(logits.grad)
            self.assertTrue(torch.isfinite(multiclass_dice_loss(logits.detach(), masks)))
            loss_plot = Path(folder) / "training-loss.png"
            save_loss_plot([{"epoch": 1, "train_loss": float(loss), "validation_loss": float(loss)}], loss_plot)
            self.assertGreater(loss_plot.stat().st_size, 0)

    def test_unverified_or_incomplete_masks_never_enter_training_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            sample = self._make_sample(folder, 1, "p1")
            manifest = {"format_version": 1, "dataset": "FOCUS", "license": "CC-BY-4.0",
                        "class_mapping": CLASS_MAPPING, "class_mapping_verified": True,
                        "samples": [{**sample, "review_status": "pending"}]}
            path = Path(folder) / "dataset.json"
            path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "Unapproved"):
                load_annotation_manifest(path)

    def test_training_and_held_out_evaluator_run_in_an_isolated_synthetic_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            samples = [self._make_sample(root, index, f"synthetic-patient-{index}")
                       for index in range(12)]
            dataset_path = root / "dataset.json"
            dataset = {
                "format_version": 1, "dataset": "FOCUS", "license": "CC-BY-4.0",
                "class_mapping": CLASS_MAPPING, "class_mapping_verified": True,
                "samples": samples,
            }
            dataset_path.write_text(json.dumps(dataset))
            output = root / "run"
            args = Namespace(
                seed=7, device="cpu", dataset=root, output=output, image_size=32,
                batch_size=4, learning_rate=0.0005, epochs=1,
            )
            with self.assertRaisesRegex(ValueError, "documented patient grouping"):
                train(args)
            dataset["patient_grouping"] = {"archive_md5": "6dbe819b119b58765e71b83a2d3c871f",
                                           "verified_by": "synthetic-test", "evidence_reference": "synthetic fixture"}
            dataset_path.write_text(json.dumps(dataset))
            manifest = train(args)
            manifest_path = output / "model-manifest.json"
            self.assertFalse(manifest["inference_enabled"])
            self.assertTrue((output / "chamber-unet5.pth").is_file())
            self.assertTrue((output / "patient-splits.json").is_file())

            report = evaluate(Namespace(
                model_manifest=manifest_path, dataset=root,
                split_file=output / "patient-splits.json", output=output / "test-evaluation",
                split="test", baseline_dpc_checkpoint=None, device="cpu",
            ))
            self.assertEqual(report["split"], "test")
            self.assertEqual(set(report["per_class"]), {"Background", "Left ventricle", "Right ventricle", "Left atrium", "Right atrium"})
            self.assertFalse(report["inference_eligible"])
            self.assertTrue((output / "test-evaluation" / "confusion-matrix.png").is_file())
            self.assertTrue((output / "test-evaluation" / "0000-overlay.png").is_file())
            recorded_report = json.loads(manifest_path.read_text())["independent_test_evaluation"]["report"]
            self.assertTrue((manifest_path.parent / recorded_report).is_file())


class InferenceAndMetricTests(unittest.TestCase):
    def test_evaluation_overlay_is_created_from_explicit_synthetic_masks(self):
        with tempfile.TemporaryDirectory() as folder:
            image_path = Path(folder) / "source.png"
            source = np.full((16, 20), 100, dtype=np.uint8)
            Image.fromarray(source).save(image_path)
            truth = np.zeros((16, 20), dtype=np.uint8)
            prediction = np.zeros((16, 20), dtype=np.uint8)
            truth[4:8, 4:8] = 1
            prediction[4:8, 4:8] = 1
            destination = Path(folder) / "overlay.png"
            overlay_comparison(image_path, truth, prediction, destination)
            self.assertTrue(destination.is_file())
            with Image.open(destination) as overlay:
                self.assertEqual(overlay.size, (60, 44))

    def test_letterbox_preprocessing_and_source_coordinate_restore(self):
        pixels = np.tile(np.arange(64, dtype=np.uint8), (32, 1))
        tensor, _source, preview, geometry = prepare_reviewed_input(pixels, 64)
        self.assertEqual(tuple(tensor.shape), (1, 1, 64, 64))
        self.assertEqual(preview.size, (64, 64))
        self.assertAlmostEqual(float(tensor.min()), 0.0, places=5)
        self.assertLessEqual(float(tensor.max()), 1.0)
        test_labels = np.zeros((64, 64), dtype=np.uint8)
        test_labels[geometry["top"]:geometry["top"] + geometry["height"],
                    geometry["left"]:geometry["left"] + geometry["width"]] = 3
        restored = restore_reviewed_labels(test_labels, geometry)
        self.assertEqual(restored.shape, pixels.shape)
        self.assertEqual(set(np.unique(restored)), {3})

    def test_background_zero_quality_gate_and_numpy_confusion_metrics(self):
        labels = np.zeros((40, 40), dtype=np.uint8)
        labels[5:10, 5:10], labels[5:10, 15:20] = 1, 2
        labels[15:20, 5:10], labels[15:20, 15:20] = 3, 4
        quality = assess_reviewed_prediction_quality(labels)
        self.assertTrue(quality["measurements_eligible"])
        clipped = labels.copy(); clipped[0, 0] = 1
        self.assertFalse(assess_reviewed_prediction_quality(clipped)["measurements_eligible"])
        matrix = confusion_matrix(labels, labels)
        scores = scores_from_confusion(matrix)
        self.assertEqual(matrix.shape, (5, 5))
        self.assertTrue(all(row["dice"] == 1 and row["iou"] == 1 for row in scores.values()))

    def test_model_loader_refuses_disabled_or_tampered_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = {"architecture": "echo-unet5", "checkpoint": "absent.pth",
                        "class_mapping": CLASS_MAPPING, "class_mapping_verified": True,
                        "inference_enabled": False,
                        "independent_test_evaluation": {"eligible": False}}
            path = Path(folder) / "model-manifest.json"
            path.write_text(json.dumps(manifest))
            manifest_digest = hashlib.sha256(path.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, "disabled until independent"):
                _load_reviewed_model(str(path), manifest_digest)


if __name__ == "__main__":
    unittest.main()
