from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from fetal_ai.link_focus_planes import (
    build_linkage_report,
    decoded_image_hash,
    index_source_images,
    link_rows,
    read_source_metadata,
)


def save_gray(path: Path, pixels):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.asarray(pixels, dtype=np.uint8), mode="L").save(path)


def test_pixel_hash_uses_decoded_grayscale_pixels(tmp_path):
    pixels = np.arange(64, dtype=np.uint8).reshape(8, 8)
    gray = tmp_path / "gray.png"
    rgb = tmp_path / "rgb.png"
    save_gray(gray, pixels)
    Image.fromarray(np.repeat(pixels[..., None], 3, axis=2), mode="RGB").save(rgb)

    assert decoded_image_hash(gray) == decoded_image_hash(rgb)


def test_unique_pixel_match_recovers_only_documented_source_patient(tmp_path):
    focus = tmp_path / "focus"
    source = tmp_path / "planes"
    pixels = np.arange(64, dtype=np.uint8).reshape(8, 8)
    save_gray(focus / "training/images/001.png", pixels)
    save_gray(source / "Images/source_A.png", pixels)
    pd.DataFrame([{
        "Image_name ": "source_A", "Patient_num ": "P-17", "Plane ": "Fetal thorax",
        "Train ": "Train",
    }]).to_csv(source / "FETAL_PLANES_DB_data.csv", sep=";", index=False)

    frame, report = build_linkage_report(focus, source)

    assert frame.iloc[0]["match_status"] == "matched_unique"
    assert frame.iloc[0]["patient_id"] == "P-17"
    assert report["matched_unique"] == 1
    assert report["unmatched"] == 0


def test_ambiguous_exact_duplicates_never_assign_a_patient_id(tmp_path):
    source = tmp_path / "planes"
    pixels = np.arange(64, dtype=np.uint8).reshape(8, 8)
    save_gray(source / "Images/source_A.png", pixels)
    save_gray(source / "Images/source_B.png", pixels)
    metadata = pd.DataFrame([
        {"Image_name": "source_A", "Patient_num": "P-1", "Plane": "Fetal thorax"},
        {"Image_name": "source_B", "Patient_num": "P-2", "Plane": "Fetal thorax"},
    ])
    index, _ = index_source_images(source, metadata)
    row = {"focus_image_path": "focus.png", "focus_image_name": "focus.png",
           "focus_split": "training", "pixel_sha256": decoded_image_hash(source / "Images/source_A.png")}

    result = link_rows([row], index).iloc[0]

    assert result["match_status"] == "ambiguous_multiple_source_images"
    assert result["patient_id"] == ""


def test_unmatched_focus_image_does_not_receive_a_patient_group(tmp_path):
    source = tmp_path / "planes"
    pixels_a = np.arange(64, dtype=np.uint8).reshape(8, 8)
    pixels_b = pixels_a.copy()
    pixels_b[0, 0] = 250
    save_gray(source / "Images/source.png", pixels_a)
    metadata = pd.DataFrame([{"Image_name": "source", "Patient_num": "P-1"}])
    index, _ = index_source_images(source, metadata)
    row = {"focus_image_path": "focus.png", "focus_image_name": "focus.png",
           "focus_split": "testing", "pixel_sha256": decoded_image_hash(Image.fromarray(pixels_b))}

    result = link_rows([row], index).iloc[0]

    assert result["match_status"] == "unmatched"
    assert result["patient_id"] == ""
