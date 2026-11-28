"""Bounded DICOM cine metadata and frame extraction."""
import math

import cv2
import numpy as np
import pydicom
from pydicom.pixels import pixel_array

from .image_processing import normalise


def cine_metadata(path):
    ds = pydicom.dcmread(path, stop_before_pixels=True)
    count = int(ds.get('NumberOfFrames', 1))
    if not 2 <= count <= 10000:
        raise ValueError('Expected a DICOM cine with two or more frames')
    frame_time = float(ds.get('FrameTime', 0))
    ticks = ds.get('FrameTimeVector')
    if ticks is not None:
        offsets = np.asarray(ticks, dtype=float)
        valid = len(offsets) == count and np.isfinite(offsets).all() and offsets[0] == 0 and np.all(offsets[1:] > 0)
        times = (offsets.cumsum() / 1000).tolist() if valid else None
        source = 'DICOM Frame Time Vector' if valid else None
    elif math.isfinite(frame_time) and frame_time > 0:
        times = [index * frame_time / 1000 for index in range(count)]
        source = 'DICOM Frame Time'
    else:
        times, source = None, None
    return {'frame_count': count, 'timestamps_seconds': times, 'timing_source': source}


def extract_dicom_frame(path, index):
    ds = pydicom.dcmread(path, stop_before_pixels=True)
    if not 0 <= index < int(ds.get('NumberOfFrames', 1)):
        raise ValueError('Frame index is outside the recording')
    if int(ds.Rows) * int(ds.Columns) > 4_000_000:
        raise ValueError('Frame exceeds the preview size limit')
    frame = pixel_array(path, index=index)
    if frame.ndim == 2:
        frame = normalise(frame)
        if ds.get('PhotometricInterpretation') == 'MONOCHROME1':
            frame = 1 - frame
        frame = np.uint8(frame * 255)
    elif frame.ndim == 3 and frame.shape[2] == 3 and frame.dtype == np.uint8:
        frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    else:
        raise ValueError('Unsupported frame format')
    ok, encoded = cv2.imencode('.png', frame)
    if not ok:
        raise ValueError('Frame encoding failed')
    return encoded.tobytes()


def track_template(frames, first_box):
    """Track a manually selected region using bounded, fixed-template correlation."""
    x, y, w, h = first_box
    first = next(frames)
    shape = first.shape[:2]
    if min(x, y) < 0 or min(w, h) < 8 or y + h > shape[0] or x + w > shape[1]:
        raise ValueError('Select a region of at least 8 pixels on each side within the frame')
    template = first[y:y+h, x:x+w]
    if template.std() < 0.01:
        raise ValueError('The selected region has insufficient texture')
    result = [{'x': x, 'y': y, 'width': w, 'height': h, 'similarity': 1.0}]
    radius = max(8, min(w, h) // 2)
    for frame in frames:
        if frame.shape[:2] != shape:
            break
        left, top = max(0, x - radius), max(0, y - radius)
        right = min(shape[1], x + w + radius)
        bottom = min(shape[0], y + h + radius)
        scores = cv2.matchTemplate(frame[top:bottom, left:right], template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (offset_x, offset_y) = cv2.minMaxLoc(scores)
        if not math.isfinite(score) or score < 0.55:
            break
        x, y = left + offset_x, top + offset_y
        result.append({'x': x, 'y': y, 'width': w, 'height': h, 'similarity': score})
    return result
