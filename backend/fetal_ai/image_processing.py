"""Decode research images without modifying the original file."""
from pathlib import Path
import math
import numpy as np
from PIL import Image, ImageOps

MAX_PIXELS = 40_000_000


def load_image(path):
    """Return a grayscale array and metadata; never assume pixel calibration."""
    if Path(path).suffix.lower() == '.dcm':
        import pydicom
        ds = pydicom.dcmread(path)
        if int(ds.Rows) * int(ds.Columns) > MAX_PIXELS or int(ds.get('NumberOfFrames', 1)) != 1:
            raise ValueError('Only bounded single-frame DICOM images are supported')
        pixels = ds.pixel_array
        if pixels.ndim == 3 and pixels.shape[2] == 3 and pixels.dtype == np.uint8:
            pixels = np.asarray(Image.fromarray(pixels).convert('L'))
        if pixels.ndim != 2:
            raise ValueError('Unsupported single-frame DICOM pixel format')
        arr = np.asarray(pixels, dtype=np.float32)
        # DICOM spacing may not correspond to ultrasound region calibration.
        metadata = {
            'format': 'DICOM', 'width': int(arr.shape[1]), 'height': int(arr.shape[0]),
            'calibration': 'Pending Clinical Configuration',
            'spatial_regions': [], 'spectral_regions': [], 'doppler_types': [],
        }
        doppler_types = {
            2: 'Colour flow', 3: 'Pulsed-wave spectral', 4: 'Continuous-wave spectral',
            5: 'Doppler mean trace', 6: 'Doppler mode trace', 7: 'Doppler maximum trace',
        }
        for region in ds.get('SequenceOfUltrasoundRegions', []):
            doppler = doppler_types.get(region.get('RegionDataType'))
            if doppler and doppler not in metadata['doppler_types']:
                metadata['doppler_types'].append(doppler)

            if (region.get('RegionSpatialFormat') in (3, 4)
                    and region.get('RegionDataType') in (3, 4, 5, 6, 7)
                    and region.get('PhysicalUnitsXDirection') == 4
                    and region.get('PhysicalUnitsYDirection') == 7):
                keys = ('RegionLocationMinX0', 'RegionLocationMinY0',
                        'RegionLocationMaxX1', 'RegionLocationMaxY1')
                refkeys = ('ReferencePixelX0', 'ReferencePixelY0',
                           'ReferencePixelPhysicalValueX', 'ReferencePixelPhysicalValueY',
                           'PhysicalDeltaX', 'PhysicalDeltaY')
                if all(key in region for key in (*keys, *refkeys)):
                    bounds = [int(region.get(key)) for key in keys]
                    x, y, vx, vy, dx, dy = [float(region.get(key)) for key in refkeys]
                    x0, y0, x1, y1 = bounds
                    if (0 <= x0 < x1 < ds.Columns and 0 <= y0 < y1 < ds.Rows and dx and dy
                            and all(math.isfinite(v) for v in (x, y, vx, vy, dx, dy))):
                        metadata['spectral_regions'].append({
                            'bounds': bounds, 'origin_px': [x0 + x, y0 + y],
                            'origin_value': [vx, vy], 'delta_xy': [dx, dy],
                        })

            # DICOM unit code 3 denotes centimetres; keep calibration local.
            if region.get('PhysicalUnitsXDirection') != 3 or region.get('PhysicalUnitsYDirection') != 3:
                continue
            delta = [abs(float(region.get(key, 0))) * 10 for key in ('PhysicalDeltaX', 'PhysicalDeltaY')]
            keys = ('RegionLocationMinX0', 'RegionLocationMinY0',
                    'RegionLocationMaxX1', 'RegionLocationMaxY1')
            bounds = [int(region.get(key, -1)) for key in keys]
            x0, y0, x1, y1 = bounds
            if (all(math.isfinite(value) and value > 0 for value in delta)
                    and 0 <= x0 < x1 < ds.Columns and 0 <= y0 < y1 < ds.Rows):
                metadata['spatial_regions'].append({'bounds': bounds, 'mm_per_pixel_xy': delta})

    else:
        with Image.open(path) as source:
            source_format = source.format
            if source_format not in ('PNG', 'JPEG'):
                raise ValueError('Only PNG, JPEG and supported DICOM are accepted')
            if source.width * source.height > MAX_PIXELS:
                raise ValueError('Image dimensions exceed the research processing limit')
            source = ImageOps.exif_transpose(source)
            metadata = {
                'format': source_format, 'width': source.width,
                'height': source.height, 'calibration': 'Not available',
                'spatial_regions': [], 'spectral_regions': [], 'doppler_types': [],
            }
            arr = np.asarray(source.convert('L'), dtype=np.float32)

    if arr.ndim != 2 or arr.size == 0 or arr.size > MAX_PIXELS or not np.isfinite(arr).all():
        raise ValueError('Invalid image pixels')
    return np.ascontiguousarray(arr, dtype=np.float32), metadata


def normalise(array):
    """Convert a nonempty, finite 2D grayscale array into float32 [0, 1]."""
    array = np.asarray(array, dtype=np.float32)
    if array.ndim != 2 or not array.size or not np.isfinite(array).all():
        raise ValueError('Expected nonempty finite grayscale pixels')
    low, high = float(array.min()), float(array.max())
    if low == high:
        return np.zeros_like(array)
    return np.ascontiguousarray(np.clip((array - low) / (high - low), 0, 1), dtype=np.float32)


def preprocess(array, box=None, size=(256, 256)):
    """Return normalized grayscale pixels; optional ROI is (left, top, right, bottom)."""
    image = Image.fromarray(np.uint8(normalise(array) * 255))
    if box is not None:
        left, top, right, bottom = box
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise ValueError('ROI lies outside the image')
        image = image.crop(box)
    resized = image.resize(size, Image.Resampling.BILINEAR)
    return np.ascontiguousarray(np.asarray(resized, dtype=np.float32) / 255)