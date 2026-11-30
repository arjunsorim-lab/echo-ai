"""Rasterize clinician-drawn chamber contours into an explicit five-class mask."""

import base64
from io import BytesIO
from pathlib import PurePosixPath
import zipfile

import numpy as np
from PIL import Image, ImageDraw


CLASS_MAPPING = {
    "Background": 0,
    "Left ventricle": 1,
    "Right ventricle": 2,
    "Left atrium": 3,
    "Right atrium": 4,
}
CHAMBERS = tuple(name for name in CLASS_MAPPING if name != "Background")


def verify_focus_source(archive_path, source_image_id, image_pixels):
    """Verify that the uploaded full image exactly matches an image in the FOCUS archive."""
    if not archive_path:
        raise ValueError("Set ECHO_FOCUS_DATASET_ARCHIVE to verify FOCUS source provenance")
    member = PurePosixPath(str(source_image_id).strip())
    allowed = {"training", "validation", "testing"}
    if member.is_absolute() or ".." in member.parts or len(member.parts) != 3 or \
       member.parts[0] not in allowed or member.parts[1] != "images" or member.suffix.lower() != ".png":
        raise ValueError("Use a FOCUS image path such as training/images/001.png")
    pixels = np.asarray(image_pixels)
    if pixels.ndim != 2 or not pixels.size or not np.isfinite(pixels).all():
        raise ValueError("The source image could not be verified as a grayscale FOCUS image")
    try:
        with zipfile.ZipFile(archive_path) as archive:
            if str(member) not in archive.namelist():
                raise ValueError("The source image path is not present in the configured FOCUS archive")
            source = np.asarray(Image.open(BytesIO(archive.read(str(member)))).convert("L"), dtype=np.uint8)
    except (OSError, zipfile.BadZipFile, KeyError) as exc:
        raise ValueError("The configured FOCUS archive could not be read") from exc
    if source.shape != pixels.shape or not np.array_equal(source, pixels.astype(np.uint8)):
        raise ValueError("Uploaded image pixels do not exactly match the stated FOCUS source image")
    return str(member)


def rasterize_chamber_contours(contours, image_size, panel_bounds):
    """Create a panel-sized label map; background is the unpainted image area."""
    if set(contours) != set(CHAMBERS):
        raise ValueError("Draw one contour for LV, RV, LA and RA")

    image_width, image_height = (int(value) for value in image_size)
    x, y, width, height = (int(value) for value in panel_bounds)
    if min(image_width, image_height, width, height) <= 0:
        raise ValueError("Image and selected panel dimensions must be positive")
    if x < 0 or y < 0 or x + width > image_width or y + height > image_height:
        raise ValueError("Selected panel lies outside the original image")

    label_map = np.zeros((height, width), dtype=np.uint8)
    for name in CHAMBERS:
        points = np.asarray(contours[name])
        if points.ndim != 2 or points.shape[1] != 2 or len(points) < 3:
            raise ValueError(f"{name} needs at least three contour points")
        if not np.issubdtype(points.dtype, np.number) or not np.isfinite(points).all():
            raise ValueError(f"{name} points must be finite image coordinates")
        points = points.astype(np.int64)
        if np.any(points[:, 0] < x) or np.any(points[:, 0] >= x + width) or \
           np.any(points[:, 1] < y) or np.any(points[:, 1] >= y + height):
            raise ValueError(f"{name} contour must stay inside the selected panel")

        layer = Image.new("1", (width, height), 0)
        local_points = [(int(px - x), int(py - y)) for px, py in points]
        ImageDraw.Draw(layer).polygon(local_points, fill=1)
        chamber_mask = np.asarray(layer, dtype=bool)
        if not chamber_mask.any():
            raise ValueError(f"{name} contour has no filled pixels")
        if np.any(chamber_mask & (label_map != 0)):
            raise ValueError("Chamber contours overlap; correct the boundaries before saving")
        label_map[chamber_mask] = CLASS_MAPPING[name]

    counts = {name: int(np.count_nonzero(label_map == class_id))
              for name, class_id in CLASS_MAPPING.items()}
    if any(counts[name] == 0 for name in CHAMBERS) or counts["Background"] == 0:
        raise ValueError("Mask must contain background and all four chamber regions")

    # Edge contact can mean that an anatomical region was clipped by the panel crop.
    for name in CHAMBERS:
        mask = label_map == CLASS_MAPPING[name]
        if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
            raise ValueError(f"{name} touches the panel edge; annotate a complete four-chamber view")
    return label_map


def png_bytes(array):
    output = BytesIO()
    Image.fromarray(np.asarray(array, dtype=np.uint8)).save(output, format="PNG")
    return output.getvalue()


def mask_preview_data_url(labels):
    """Encode the categorical label map with distinct colors for visual review."""
    palette = np.asarray([
        (12, 12, 12), (238, 89, 89), (80, 145, 245),
        (242, 190, 66), (67, 175, 126),
    ], dtype=np.uint8)
    coloured = palette[np.asarray(labels, dtype=np.uint8)]
    return "data:image/png;base64," + base64.b64encode(png_bytes(coloured)).decode("ascii")
