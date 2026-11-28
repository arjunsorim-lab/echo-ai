"""Identical FOCUS letterbox and intensity transforms for training and inference."""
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
