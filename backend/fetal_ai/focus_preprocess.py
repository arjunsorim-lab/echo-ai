"""FOCUS letterbox and safe removal of printed labels from panel margins."""
import base64
import csv
from io import BytesIO, StringIO
import subprocess

import numpy as np
from PIL import Image


def focus_canvas(pixels, *, size=256, mask=False):
    height, width = pixels.shape
    scale = size / max(height, width)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    x, y = (size - w) // 2, (size - h) // 2
    pixels = np.asarray(pixels, dtype=np.float32)
    if not mask:
        pixels = (pixels - pixels.min()) / max(float(np.ptp(pixels)), 1e-6)
    method = Image.Resampling.NEAREST if mask else Image.Resampling.BILINEAR
    resized = np.asarray(Image.fromarray(pixels).resize((w, h), method), dtype=np.float32)
    canvas = np.zeros((size, size), dtype=np.float32)
    canvas[y:y+h, x:x+w] = resized > 0 if mask else resized
    return canvas, (x, y, w, h)


def remove_margin_text(pixels, *, scale=4):
    """Suppress OCR-confirmed text on dark panel margins without cropping pixels."""
    source = np.asarray(pixels)
    if source.ndim == 3:
        gray = np.asarray(Image.fromarray(source.astype(np.uint8)).convert('L'))
    elif source.ndim == 2:
        gray = source.astype(np.uint8, copy=True)
    else:
        raise ValueError('Expected a grayscale or RGB panel')
    height, width = gray.shape
    if not height or not width:
        raise ValueError('Panel cannot be empty')

    expanded = np.repeat(np.repeat(gray, scale, axis=0), scale, axis=1)
    buffer = BytesIO()
    Image.fromarray(expanded).save(buffer, format='PNG')
    try:
        result = subprocess.run(
            ['tesseract', 'stdin', 'stdout', '--psm', '11', 'tsv'],
            input=buffer.getvalue(), capture_output=True, timeout=5, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return gray, {'method': 'unchanged; OCR unavailable', 'regions': [], 'removed_pixels': 0}

    cleaned = gray.copy()
    regions = []
    reader = csv.DictReader(StringIO(result.stdout.decode('utf-8', errors='replace')), delimiter='\t')
    for row in reader:
        word = (row.get('text') or '').strip()
        try:
            confidence = float(row.get('conf', '-1'))
            left, top = int(row['left']) // scale, int(row['top']) // scale
            right = (int(row['left']) + int(row['width']) + scale - 1) // scale
            bottom = (int(row['top']) + int(row['height']) + scale - 1) // scale
        except (ValueError, TypeError, KeyError):
            continue
        # Only strip text in the top and bottom label bands, never inside the scan.
        # Low-confidence OCR is still useful for noisy scanner text, but the
        # dark-margin check below remains mandatory before pixels are changed.
        if (not word or confidence < 5 or right <= left or bottom <= top
                or not (top < height * 0.24 or bottom > height * 0.84)):
            continue
        left, right = max(0, left - 1), min(width, right + 1)
        top, bottom = max(0, top - 1), min(height, bottom + 1)
        if bottom <= top or right <= left:
            continue
        # Do not erase any box over bright ultrasound tissue. Label boxes sit on dark margins.
        ring = gray[max(0, top - 3):min(height, bottom + 3),
                    max(0, left - 3):min(width, right + 3)].copy()
        # The median ignores bright OCR strokes when estimating the dark margin.
        local = float(np.median(ring)) if ring.size else 255
        if local > 72:
            continue
        box = gray[top:bottom, left:right]
        # OCR can mistake bright anatomy for a low-confidence word. Keep boxes
        # with broad bright content, and erase only bright strokes for uncertain text.
        if confidence < 30:
            if float(np.mean(box > 72)) > 0.40:
                continue
            cleaned[top:bottom, left:right] = np.where(box > local + 30, local, box)
        else:
            # Confident labels on a dark margin can be replaced as a whole box.
            cleaned[top:bottom, left:right] = np.uint8(local)
        regions.append([left, top, right - left, bottom - top])
    return cleaned, {
        'method': 'OCR-confirmed dark-margin text suppression; source geometry preserved',
        'regions': regions,
        'removed_pixels': int(np.count_nonzero(cleaned != gray)),
    }


def image_data_url(pixels, *, mode='L'):
    buffer = BytesIO()
    Image.fromarray(np.asarray(pixels, dtype=np.uint8)).convert(mode).save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')
