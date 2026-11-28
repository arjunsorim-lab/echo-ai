"""Heuristic montage splitting and OCR. Outputs are unverified research data."""
import base64
import re
import shutil
import subprocess
import cv2
import numpy as np
from .image_processing import normalise
from .quality_analysis import quality_stats
from .inference import infer_region

LABELS = [
    (r'\b3vt\b', 'Three-vessel-and-trachea view (3VT)'),
    (r'\b3vv\b', 'Three-vessel view'),
    (r'\babdominal\s+situs\b', 'Abdominal situs'),
    (r'\b(?:bicaval|svc\s*(?:and|/)\s*ivc)\b', 'Bicaval view (SVC and IVC)'),
    (r'\bpulmonary\s+ven(?:ous|s?)\b', 'Pulmonary venous connections'),
    (r'\bshort[ -]axis\b(?!.*\brvot\b)', 'Short-axis views'),

    (r'\b(?:three|3)[\s-]*(?:vessel|vessels).*?(?:trachea|tracheal)', 'Three-vessel-and-trachea view (3VT)'),
    (r'\b(?:three|3)[\s-]*(?:vessel|vessels)', 'Three-vessel view'),
    (r'\b(?:four|4)[\s-]*chamber', 'Four-chamber view'),
    (r'\b(?:five|5)[\s-]*chamber', 'Five-chamber view'),
    (r'\b(?:lvot|left\s+ventricular?\s+outflow)', 'Left ventricular outflow tract (LVOT)'),
    (r'\b(?:rvot|right\s+ventricular?\s+outflow)', 'Right ventricular outflow tract (RVOT)'),
    (r'\bsystemic\s+veins?', 'Systemic veins'),
    (r'\bductal\s+arch', 'Ductal arch'),
    (r'\baortic\s+arch', 'Aortic arch'),
    (r'\b(?:venae?\s+cav(?:a|ae)|vena\s+cava)', 'Venae cavae'),
    (r'\babdom(?:en|inal)', 'Abdominal view'),
]


def extract_text(image):
    if not shutil.which('tesseract'):
        return None
    enlarged = cv2.resize(image, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    ok, encoded = cv2.imencode('.png', enlarged)
    if not ok:
        return ''
    try:
        result = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '6'], input=encoded.tobytes(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20, check=True)
        return result.stdout.decode('utf-8', errors='replace').strip()
    except (OSError, subprocess.SubprocessError):
        return None


def detect_regions(pixels):
    image = (normalise(pixels) * 255).astype('uint8')
    h, w = image.shape
    mask = cv2.threshold(image, 50, 255, cv2.THRESH_BINARY)[1]
    border = max(2, min(h, w) // 70)
    mask[:border] = 0; mask[-border:] = 0; mask[:, :border] = 0; mask[:, -border:] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    candidates = []
    for x, y, width, height, area in stats[1:count]:
        if area < h*w*.004 or width < w*.1 or height < h*.1:
            continue
        # Separate vertically touching regions at a narrow waist, without assuming a grid.
        if height > width * 1.55:
            profile = np.count_nonzero(mask[y:y+height, x:x+width], axis=1)
            middle = profile[int(height*.3):int(height*.7)]
            cut = int(height*.3) + int(np.argmin(middle))
            if profile[cut] < width*.2 and min(cut, height-cut) > h*.1:
                candidates.extend([(x,y,width,cut), (x,y+cut,width,height-cut)])
                continue
        candidates.append((x,y,width,height))
    if len(candidates) < 2:
        return [(0, 0, w, h)]
    # Headers can join a region to a neighbor; trim obvious overlaps.
    corrected = []
    for x, y, width, height in candidates:
        for nx, ny, nw, nh in candidates:
            overlap_y = max(0, min(y + height, ny + nh) - max(y, ny))
            if nx > x and nx < x + width and overlap_y > min(height, nh) * .65 and x + width > nx + nw * .65:
                width = nx - x
        if width > 0:
            corrected.append((x, y, width, height))
    return sorted(corrected, key=lambda box: (box[1] // max(1, h//12), box[0]))[:20]


def analyse_montage(pixels):
    image = (normalise(pixels)*255).astype('uint8')
    boxes = detect_regions(pixels)
    full_text = extract_text(image)
    results = []
    for index, (x,y,w,h) in enumerate(boxes):
        crop = image[y:y+h, x:x+w]
        text = extract_text(crop)
        matched = next((label for pattern, label in LABELS if text and re.search(pattern, text, re.I)), None)
        ok, encoded = cv2.imencode('.png', crop)
        results.append({'id': index + 1, 'bounds': [int(x),int(y),int(w),int(h)], 'preview': 'data:image/png;base64,' + base64.b64encode(encoded).decode() if ok else None, 'view': matched, 'method': 'OCR label' if matched else 'Uncertain', 'ocr_text': text, 'verified': False, 'statistics': quality_stats(crop)})
        results[-1]['classification'] = infer_region(pixels[y:y+h, x:x+w], 'classifier')
        results[-1]['segmentation'] = infer_region(crop, 'segmentation')
    measurements = []
    match = re.search(r'cardiac\s*axis\s*[:=]?\s*(\d{1,3}(?:\.\d+)?)\s*(?:°|º|degrees?|\*)', full_text or '', re.I)
    if match:
        measurements.append({'name': 'Cardiac axis', 'value': float(match.group(1)), 'unit': 'degrees', 'source': 'Printed text (OCR)', 'verified': False, 'raw_text': match.group(0)})
    for rate in re.finditer(r'\b(?:fhr|fetal\s+heart\s+rate)\s*[:=]?\s*(\d{2,3})\s*(?:bpm|beats/min)\b', full_text or '', re.I):
        measurements.append({'name': 'Reported fetal heart rate', 'value': int(rate.group(1)), 'unit': 'bpm', 'source': 'Printed text (OCR)', 'verified': False, 'raw_text': rate.group(0)})
    return {'version': 3, 'regions': results, 'measurements': measurements, 'ocr_status': 'Available' if full_text is not None else 'Unavailable: Tesseract missing or failed', 'model_status': 'Research models configured' if any(r[key]['status'] == 'Research inference complete' for r in results for key in ('classification', 'segmentation')) else 'Model Unavailable', 'montage_detected': len(boxes) > 1, 'full_image_ocr': full_text}
