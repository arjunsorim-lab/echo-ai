"""Technical statistics only: no clinical quality threshold is implied."""
import numpy as np
import cv2
from .image_processing import normalise


def quality_stats(image):
    pixels = normalise(image)
    hist, _ = np.histogram(pixels, bins=256, range=(0, 1))
    probabilities = hist[hist > 0] / pixels.size
    sharpness = float(cv2.Laplacian(pixels, cv2.CV_32F).var()) if min(pixels.shape) >= 3 else None
    return {'mean_brightness_normalized': float(np.mean(pixels)), 'contrast_std_normalized': float(np.std(pixels)), 'laplacian_variance_normalized': sharpness, 'texture_entropy_bits': float(-np.sum(probabilities * np.log2(probabilities))), 'nonzero_pixel_fraction': float(np.mean(pixels > 0)), 'width': int(pixels.shape[1]), 'height': int(pixels.shape[0]), 'interpretation': 'Technical statistics only; clinical suitability not assessed'}
