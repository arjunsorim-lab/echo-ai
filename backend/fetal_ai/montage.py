"""Research montage splitting and OCR; labels and measurements need review."""
import base64
from io import BytesIO
import re
import shutil
import subprocess

import numpy as np
from PIL import Image

from .image_processing import normalise
from .inference import infer_region
from .scientific_measurements import extract_axis_dataset

ANALYSIS_VERSION = 6

LABELS = [
    (r'\b3vt\b', 'Three-vessel-and-trachea view (3VT)'),
    (r'\b(?:three|3)[\s-]*(?:vessels?).*?(?:trachea|tracheal)', 'Three-vessel-and-trachea view (3VT)'),
    (r'\b3vv\b', 'Three-vessel view'),
    (r'\b(?:three|3)[\s-]*(?:vessels?)\b', 'Three-vessel view'),
    (r'\babdominal\s+situs\b', 'Abdominal situs'),
    (r'\b(?:bicaval|svc\s*(?:and|/)\s*ivc)\b', 'Bicaval view (SVC and IVC)'),
    (r'\bpulmonary\s+ven(?:ous|s?)\b', 'Pulmonary venous connections'),
    (r'\b(?:four|4)[\s-]*chamber', 'Four-chamber view'),
    (r'\b(?:five|5)[\s-]*chamber', 'Five-chamber view'),
    (r'\b(?:lvot|left\s+ventricular?\s+outflow)', 'Left ventricular outflow tract (LVOT)'),
    (r'\b(?:rvot|right\s+ventricular?\s+outflow)', 'Right ventricular outflow tract (RVOT)'),
    (r'\b(?:short[ -]axis)\b', 'Short-axis views'),
    (r'\bsystemic\s+veins?', 'Systemic veins'),
    (r'\bductal\s+arch', 'Ductal arch'),
    (r'\baortic\s+arch', 'Aortic arch'),
    (r'\b(?:venae?\s+cav(?:a|ae)|vena\s+cava)', 'Venae cavae'),
    (r'\babdom(?:en|inal)', 'Abdominal view'),
]

AXIS_RE = re.compile(
    r'cardiac\s*axis\s*[:=]?\s*(\d{1,3}(?:[.,]\d+)?)\s*(?:°|º|degrees?\b|\*|")',
    re.I,
)
RATE_RE = re.compile(
    r'\b(?:fhr|fetal\s+heart\s+rate)\s*[:=]?\s*(\d{2,3})\s*(?:bpm|beats/min)\b',
    re.I,
)


def encode_png(image):
    buffer = BytesIO()
    Image.fromarray(np.asarray(image, dtype=np.uint8)).save(buffer, format='PNG')
    return buffer.getvalue()


def extract_text(image, psm=6, scale=4, nearest=False):
    """Read source text. None means OCR could not run; '' means no text."""
    if not shutil.which('tesseract'):
        return None
    array = np.asarray(image, dtype=np.uint8)
    if array.ndim != 2 or array.size == 0:
        return ''
    h, w = array.shape
    # Bound OCR output size even for high-resolution scanner exports.
    scale = min(float(scale), 3000 / max(h, w))
    if nearest and scale >= 1 and scale.is_integer():
        factor = int(scale)
        enlarged = np.repeat(np.repeat(array, factor, axis=0), factor, axis=1)
    else:
        method = Image.Resampling.NEAREST if nearest else Image.Resampling.BICUBIC
        enlarged = np.asarray(Image.fromarray(array).resize(
            (max(1, round(w * scale)), max(1, round(h * scale))), method
        ))
    try:
        result = subprocess.run(
            ['tesseract', 'stdin', 'stdout', '--psm', str(psm)],
            input=encode_png(enlarged), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=10, check=True,
        )
        return result.stdout.decode('utf-8', errors='replace').strip()
    except (OSError, subprocess.SubprocessError):
        return None


def detect_grid_regions(pixels):
    """Find a candidate 3-by-3 montage using dark gutters and nonempty tiles.

    Never assign anatomy from panel position. This is a layout heuristic only.
    Returns original-image (x, y, width, height) coordinates.
    """
    image = (normalise(pixels) * 255).astype(np.uint8)
    mask = image > 65
    rows = np.flatnonzero(mask.mean(axis=1) > 0.04)
    cols = np.flatnonzero(mask.mean(axis=0) > 0.04)
    if not len(rows) or not len(cols):
        return []

    top, bottom = int(rows[0]), int(rows[-1]) + 1
    left, right = int(cols[0]), int(cols[-1]) + 1
    mask = mask[top:bottom, left:right]
    h, w = mask.shape
    if min(h, w) < 150:
        return []

    def find_cuts(profile, length):
        cuts = [0]
        for fraction in (1 / 3, 2 / 3):
            centre = round(length * fraction)
            radius = max(2, round(length * 0.045))
            lo, hi = centre - radius, centre + radius + 1
            cut = lo + int(np.argmin(profile[lo:hi]))
            if profile[cut] > 0.08 or profile[cut] > 0.35 * np.median(profile[lo:hi]):
                return None
            cuts.append(cut)
        return cuts + [length]

    ys = find_cuts(mask.mean(axis=1), h)
    xs = find_cuts(mask.mean(axis=0), w)
    if xs is None or ys is None:
        return []

    boxes = []
    for row in range(3):
        for col in range(3):
            x, y = xs[col], ys[row]
            width, height = xs[col + 1] - x, ys[row + 1] - y
            if min(width, height) <= 0 or mask[y:y + height, x:x + width].mean() < 0.12:
                return []
            boxes.append((left + x, top + y, width, height))
    return boxes


def detect_regions(pixels):
    """Keep the existing connected-component fallback for other layouts."""
    image = (normalise(pixels) * 255).astype(np.uint8)
    h, w = image.shape
    try:
        import cv2  # Optional existing dependency for non-grid images.
    except ImportError:
        return [(0, 0, w, h)]

    mask = cv2.threshold(image, 50, 255, cv2.THRESH_BINARY)[1]
    border = max(2, min(h, w) // 70)
    mask[:border] = 0
    mask[-border:] = 0
    mask[:, :border] = 0
    mask[:, -border:] = 0
    mask = cv2.morphologyEx(
        mask, cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
    )
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    candidates = []
    for x, y, width, height, area in stats[1:count]:
        if area < h * w * .004 or width < w * .1 or height < h * .1:
            continue
        if height > width * 1.55:
            profile = np.count_nonzero(mask[y:y + height, x:x + width], axis=1)
            middle = profile[int(height * .3):int(height * .7)]
            if middle.size:
                cut = int(height * .3) + int(np.argmin(middle))
                if profile[cut] < width * .2 and min(cut, height - cut) > h * .1:
                    candidates.extend([(x, y, width, cut), (x, y + cut, width, height - cut)])
                    continue
        candidates.append((x, y, width, height))
    if len(candidates) < 2:
        return [(0, 0, w, h)]
    corrected = []
    for x, y, width, height in candidates:
        for nx, ny, nw, nh in candidates:
            overlap_y = max(0, min(y + height, ny + nh) - max(y, ny))
            if nx > x and nx < x + width and overlap_y > min(height, nh) * .65 and x + width > nx + nw * .65:
                width = nx - x
        if width > 0:
            corrected.append((int(x), int(y), int(width), int(height)))
    return sorted(corrected, key=lambda box: (box[1] // max(1, h // 12), box[0]))[:20]


def parse_axis(text, source):
    match = AXIS_RE.search(text or '')
    if not match:
        return None
    value = float(match.group(1).replace(',', '.'))
    if not 0 <= value <= 180:
        return None
    return {
        'name': 'Cardiac axis', 'value': value, 'unit': 'degrees',
        'source': source, 'verified': False, 'raw_text': text,
    }


def extract_cardiac_axis_header(image):
    """Read the top header of a detected grid, with full source coordinates."""
    h, w = image.shape
    crop = image[:max(1, round(h * .043)), round(w * .325):round(w * .74)]
    text = extract_text(crop, psm=7, scale=5, nearest=True)
    return parse_axis(text, 'Printed image header (OCR)')


def match_label(text):
    return next((label for pattern, label in LABELS if text and re.search(pattern, text, re.I)), None)


def panel_text(crop):
    # Small labels typically sit at the lower edge; do not let a full-image
    # heading label multiple separate panels.
    h = crop.shape[0]
    caption = crop[max(0, h - max(12, round(h * .10))):]
    text = extract_text(caption, psm=7, scale=5)
    matched = match_label(text)
    if matched:
        return text, matched
    full = extract_text(crop, psm=11, scale=4)
    return '\n'.join(t for t in (text, full) if t) if (text is not None or full is not None) else None, match_label(full)


LANDMARK_VIEWS = {
    'Cardiac axis angle': {'Four-chamber view'},
    'Left ventricular dimension': {'Four-chamber view'},
    'Right ventricular dimension': {'Four-chamber view'},
    'Left ventricular length': {'Four-chamber view'},
    'Right ventricular length': {'Four-chamber view'},
    'Left atrial dimension': {'Four-chamber view'},
    'Right atrial dimension': {'Four-chamber view'},
    'Mitral annulus': {'Four-chamber view'},
    'Tricuspid annulus': {'Four-chamber view'},
    'Aortic valve diameter': {'Five-chamber view', 'Left ventricular outflow tract (LVOT)'},
    'Pulmonary valve diameter': {'Right ventricular outflow tract (RVOT)', 'Short-axis views', 'Three-vessel view'},
    'Aortic diameter': {'Three-vessel view', 'Three-vessel-and-trachea view (3VT)', 'Aortic arch'},
    'Pulmonary artery diameter': {'Three-vessel view', 'Three-vessel-and-trachea view (3VT)', 'Right ventricular outflow tract (RVOT)', 'Short-axis views'},
    'Superior vena cava diameter': {'Three-vessel-and-trachea view (3VT)', 'Bicaval view (SVC and IVC)', 'Systemic veins', 'Venae cavae'},
    'Aortic isthmus diameter': {'Aortic arch'},
    'Ductal arch diameter': {'Ductal arch'},
}

def supported_landmarks(view):
    return [name for name, views in LANDMARK_VIEWS.items() if view in views]


def analyse_montage(pixels):
    image = (normalise(pixels) * 255).astype(np.uint8)
    grid_boxes = detect_grid_regions(pixels)
    boxes = grid_boxes or detect_regions(pixels)

    full_text = extract_text(image, psm=11)
    measurements = extract_axis_dataset(pixels)
    axis = measurements[0] if measurements else parse_axis(full_text, 'Printed text (OCR)')
    if axis and not measurements:
        measurements.append(axis)
    for rate in RATE_RE.finditer(full_text or ''):
        measurements.append({
            'name': 'Reported fetal heart rate', 'value': int(rate.group(1)),
            'unit': 'bpm', 'source': 'Printed text (OCR)',
            'verified': False, 'raw_text': rate.group(0),
        })

    results = []
    for index, (x, y, w, h) in enumerate(boxes):
        crop = image[y:y + h, x:x + w]
        if not crop.size:
            continue
        text, matched = panel_text(crop)
        result = {
            'id': index + 1,
            'bounds': [int(x), int(y), int(w), int(h)],
            'preview': 'data:image/png;base64,' + base64.b64encode(encode_png(crop)).decode(),
            'view': matched,
            'supported_landmarks': supported_landmarks(matched),
            'method': 'OCR label' if matched else 'Uncertain',
            'ocr_text': text,
            'verified': False,
            'classification': infer_region(pixels[y:y + h, x:x + w], 'classifier'),
            # The existing confirmed-four-chamber endpoint runs FOCUS.
            'segmentation': {'status': 'Awaiting appropriate view selection'},
        }
        results.append(result)

    any_inferred = any(
        r['classification'].get('status') == 'Research inference complete'
        for r in results
    )
    any_text = full_text is not None or any(r['ocr_text'] is not None for r in results) or axis is not None
    return {
        'version': ANALYSIS_VERSION,
        'regions': results,
        'measurements': measurements,
        'ocr_status': 'Available' if any_text else 'Unavailable: Tesseract missing or failed',
        'model_status': 'Research inference complete on one or more panels' if any_inferred else 'Model Unavailable',
        'montage_detected': len(results) > 1,
        'layout_method': 'NumPy 3 × 3 gutter heuristic' if grid_boxes else 'Connected-component/single-frame fallback',
        'full_image_ocr': full_text,
    }
