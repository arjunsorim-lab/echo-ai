import re
import shutil
import subprocess
from io import BytesIO

import numpy as np
from PIL import Image


def parse_measurement(text):
    match = re.search(r'cardiac\s*axis\s*[:=]?\s*(\d{1,3}(?:[.,]\d+)?)\s*(?:°|º|degrees?|\*|")', text, re.I)
    if not match:
        return None
    value = float(match.group(1).replace(',', '.'))
    if not 0 <= value <= 180:
        return None
    result = {'name': 'Cardiac axis', 'value': value, 'unit': 'degrees', 'source': 'Printed image header (OCR)', 'verified': False, 'raw_text': text}
    limits = re.match(r'\s*\(\s*(\d+(?:[.,]\d+)?)\s*[°º*"\']?\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*[°º*"\']?\s*\)', text[match.end():])
    if limits:
        lower, upper = [float(v.replace(',', '.')) for v in limits.groups()]
        if 0 <= lower < upper <= 180:
            values = np.array([lower, value, upper], dtype=np.float32)
            try:
                import torch
                values = torch.tensor(values).numpy()
            except ImportError:
                pass
            result.update(reference_min=lower, reference_max=upper, reference_width=round(float(values[2]-values[0]), 2), distance_from_lower=round(float(values[1]-values[0]), 2), distance_from_upper=round(float(values[2]-values[1]), 2))
    return result


def read_header(image):
    h, w = image.shape
    header = image[:max(1, round(h * 0.043)), round(w * 0.325):round(w * 0.74)]
    if not header.size:
        return ''
    enlarged = np.repeat(np.repeat(header, 5, axis=0), 5, axis=1)
    buffer = BytesIO()
    Image.fromarray(enlarged).save(buffer, format='PNG')
    try:
        output = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '7'], input=buffer.getvalue(), capture_output=True, timeout=10, check=True)
        return output.stdout.decode('utf-8', errors='replace').strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def extract_axis_dataset(pixels):
    array = np.asarray(pixels, dtype=np.float32)
    if array.ndim != 2 or not array.size or not np.isfinite(array).all() or not shutil.which('tesseract'):
        return []
    minimum, maximum = array.min(), array.max()
    if maximum == minimum:
        return []
    image = ((array - minimum) / (maximum - minimum) * 255).astype(np.uint8)
    rows = np.flatnonzero((image > 65).mean(axis=1) > 0.04)
    columns = np.flatnonzero((image > 65).mean(axis=0) > 0.04)
    if not len(rows) or not len(columns):
        return []
    cropped = image[rows[0]:rows[-1]+1, columns[0]:columns[-1]+1]
    square = np.asarray(Image.fromarray(cropped).resize((448, 448), Image.Resampling.BICUBIC))
    for candidate in (cropped, image, square):
        result = parse_measurement(read_header(candidate))
        if result:
            return [result]
    return []
