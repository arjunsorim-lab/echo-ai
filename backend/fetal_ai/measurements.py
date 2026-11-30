"""Research formulas. Inputs must be verified and in consistent units."""
import numpy as np


def research_area_ratio(cardiac_pixels, thoracic_pixels, heart_outside_fraction):
    """Return a raw candidate only for nonempty, mostly contained masks."""
    values = np.asarray([cardiac_pixels, thoracic_pixels, heart_outside_fraction], dtype=float)
    if not np.isfinite(values).all() or cardiac_pixels <= 0 or thoracic_pixels <= cardiac_pixels or heart_outside_fraction > 0.01:
        return None
    return float(np.divide(cardiac_pixels, thoracic_pixels))


def distance_mm(a, b, spacing):
    points = np.asarray([a, b], dtype=float)
    scale = np.asarray(spacing, dtype=float)
    if points.shape != (2, 2) or scale.shape != (2,) or not np.isfinite(points).all() or not np.isfinite(scale).all() or np.any(scale <= 0):
        raise ValueError('Calibrated pixel spacing is required')
    return float(np.linalg.norm((points[1] - points[0]) * scale))


def distance_pixels(a, b):
    """Return a research pixel distance when physical calibration is absent."""
    points = np.asarray([a, b], dtype=np.float64)
    if points.shape != (2, 2) or not np.isfinite(points).all() or np.array_equal(points[0], points[1]):
        raise ValueError('Two distinct finite landmarks are required')
    return float(np.linalg.norm(points[1] - points[0]))


def cardiac_axis_degrees(vector, reference):
    vectors = np.asarray([vector, reference], dtype=float)
    if vectors.shape != (2, 2) or not np.isfinite(vectors).all() or np.any(np.linalg.norm(vectors, axis=1) == 0):
        raise ValueError('Finite non-zero two-dimensional vectors are required')
    a, b = vectors
    # atan2 keeps the direction of the angle between the two vectors.
    return float(np.degrees(np.arctan2(a[0]*b[1]-a[1]*b[0], np.dot(a, b))))


def validated_spacing(region):
    """Read physical pixel spacing only when both values are finite and positive."""
    spacing = np.asarray(region.get('mm_per_pixel_xy', []), dtype=float)
    if spacing.shape != (2,) or not np.isfinite(spacing).all() or np.any(spacing <= 0):
        raise ValueError('Valid positive DICOM pixel spacing is required')
    return spacing


def fractional_shortening(diastolic, systolic):
    if not np.isfinite([diastolic, systolic]).all() or diastolic <= 0 or systolic < 0 or systolic > diastolic:
        raise ValueError('Invalid chamber dimensions')
    return 100 * (diastolic - systolic) / diastolic


def ventricular_ratio(left, right):
    values = np.asarray([left, right], dtype=np.float64)
    if not np.isfinite(values).all() or np.any(values <= 0):
        raise ValueError('Both ventricular dimensions must be positive finite measurements in the same units')
    return float(np.divide(values[0], values[1]))


def myocardial_performance_index(ict, irt, et):
    if min(ict, irt) < 0 or et <= 0:
        raise ValueError('Invalid time intervals')
    return (ict + irt) / et


def pulsatility_index(systolic, diastolic, mean):
    if mean == 0:
        raise ValueError('Mean velocity must be non-zero')
    return (systolic - diastolic) / mean


def resistance_index(systolic, diastolic):
    if systolic == 0:
        raise ValueError('Systolic velocity must be non-zero')
    return (systolic - diastolic) / systolic


def z_score(value, reference_mean, reference_sd):
    if not np.isfinite([value, reference_mean, reference_sd]).all() or reference_sd <= 0:
        raise ValueError('Reference standard deviation must be positive')
    return (value-reference_mean)/reference_sd


def mean(values):
    if not values:
        raise ValueError('At least one value is required')
    return sum(values) / len(values)


def standard_deviation(values):
    average = mean(values)
    return np.sqrt(sum((value - average) ** 2 for value in values) / len(values))


def polygon_area(points):
    polygon = np.asarray(points, dtype=np.float64)
    if polygon.ndim != 2 or polygon.shape[1] != 2 or len(polygon) < 3 or not np.isfinite(polygon).all():
        raise ValueError('Invalid contour')
    x, y = polygon[:, 0], polygon[:, 1]
    return abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


def chamber_area(points, regions, image_size):
    """Return a calibrated area, or a research pixel area when uncalibrated."""
    area = float(polygon_area(points))
    if area <= 0 or len(set(map(tuple, points))) != len(points):
        raise ValueError('Contour must enclose a positive area with distinct points')
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
    edges = list(zip(points, points[1:] + points[:1]))
    for i, (a, b) in enumerate(edges):
        for j in range(i + 1, len(edges)):
            if j == i + 1 or (i == 0 and j == len(edges) - 1):
                continue
            c, d = edges[j]
            def on(p, q, r):
                return min(p[0],r[0]) <= q[0] <= max(p[0],r[0]) and min(p[1],r[1]) <= q[1] <= max(p[1],r[1])
            x, y, z, w = cross(a,b,c), cross(a,b,d), cross(c,d,a), cross(c,d,b)
            if (x*y < 0 and z*w < 0) or any(v == 0 and on(p,q,r) for v,p,q,r in ((x,a,c,b),(y,a,d,b),(z,c,a,d),(w,c,b,d))):
                raise ValueError('Contour must not intersect itself')
    if not image_size or not all(0 <= x < image_size[0] and 0 <= y < image_size[1] for x, y in points):
        raise ValueError('Contour points must lie within the image')
    matches = [r for r in regions if all(r['bounds'][0] <= x <= r['bounds'][2] and r['bounds'][1] <= y <= r['bounds'][3] for x,y in points)]
    if len(matches) > 1:
        raise ValueError('Contour calibration is ambiguous')
    if matches:
        sx, sy = validated_spacing(matches[0])
        return {'value': area * sx * sy, 'unit': 'mm²', 'calibration': matches[0]}
    if regions:
        raise ValueError('Contour must be inside a calibrated region')
    return {'value': area, 'unit': 'pixels²', 'calibration': None}


def fetal_heart_rate(cycle_seconds):
    if cycle_seconds <= 0:
        raise ValueError('Cycle duration must be positive')
    return float(np.divide(60.0, cycle_seconds))


def cine_measurements(timestamps, beats, end_diastolic_frame=None, end_systolic_frame=None,
                      ed_area=None, es_area=None, ed_dimension=None, es_dimension=None):
    times = np.asarray(timestamps, dtype=np.float64)
    if times.ndim != 1 or len(times) < 2 or not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
        raise ValueError('Valid increasing DICOM frame timestamps are required')
    values = []
    if beats:
        frames = np.asarray(beats, dtype=np.int64)
        if np.any(frames < 0) or np.any(frames >= len(times)) or np.any(np.diff(frames) <= 0):
            raise ValueError('Beat frames must be distinct, increasing, and inside the DICOM cine')
        elapsed = times[frames[-1]] - times[frames[0]]
        if elapsed <= 0:
            raise ValueError('Marked beats must span positive acquisition time')
        rate = float(np.divide(60.0 * (len(frames) - 1), elapsed))
        values.append({'name': 'Heart rate', 'value': rate, 'unit': 'bpm',
                       'source': 'Manually marked DICOM cine beats and acquisition timestamps', 'verified': False})
    phases = [end_diastolic_frame, end_systolic_frame]
    if any(frame is not None for frame in phases):
        if any(frame is None or frame < 0 or frame >= len(times) for frame in phases):
            raise ValueError('Both marked cardiac phase frames must be inside the DICOM cine')
        if end_diastolic_frame >= end_systolic_frame:
            raise ValueError('Mark end diastole before end systole in the cine')
        if times[end_systolic_frame] <= times[end_diastolic_frame]:
            raise ValueError('Cardiac phases must have increasing DICOM acquisition times')
        for name, diastolic, systolic in (('Fractional area change', ed_area, es_area),
                                          ('Fractional shortening', ed_dimension, es_dimension)):
            if diastolic is None and systolic is None:
                continue
            if diastolic is None or systolic is None or not np.isfinite([diastolic, systolic]).all() or diastolic <= 0 or systolic < 0 or systolic > diastolic:
                raise ValueError(f'Valid matching end-diastolic and end-systolic values are required for {name.lower()}')
            result = float(np.divide(100.0 * (diastolic - systolic), diastolic))
            values.append({'name': name, 'value': result, 'unit': '%',
                           'source': 'Manual measurements at marked DICOM cine phases', 'verified': False})
    return values


def contour_measurement(heart, thorax, regions, image_size=None):
    """Measure manually drawn contours sharing one calibrated image region."""
    import cv2

    # Area ordering alone cannot establish containment. Reject crossings and
    # self-intersections before returning any ratio.
    def segments_intersect(a, b, c, d):
        def orient(p, q, r):
            return (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])
        def on_segment(p, q, r):
            return min(p[0], r[0]) <= q[0] <= max(p[0], r[0]) and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])
        x, y, z, w = orient(a,b,c), orient(a,b,d), orient(c,d,a), orient(c,d,b)
        return ((x > 0 > y or y > 0 > x) and (z > 0 > w or w > 0 > z)) or any((v == 0 and on_segment(p,q,r)) for v,p,q,r in ((x,a,c,b),(y,a,d,b),(z,c,a,d),(w,c,b,d)))

    def edges(points):
        return list(zip(points, points[1:] + points[:1]))

    for contour in (heart, thorax):
        polygon_area(contour)
        segments = edges(contour)
        if len(set(map(tuple, contour))) != len(contour) or any(segments_intersect(*segments[i], *segments[j]) for i in range(len(segments)) for j in range(i+1, len(segments)) if j != i+1 and not (i == 0 and j == len(segments)-1)):
            raise ValueError('Contours must be simple, non-self-intersecting polygons')
    outline = np.asarray(thorax, dtype=np.float32).reshape(-1, 1, 2)
    if any(cv2.pointPolygonTest(outline, tuple(map(float, p)), False) < 0 for p in heart) or any(segments_intersect(*a, *b) for a in edges(heart) for b in edges(thorax)):
        raise ValueError('The cardiac contour must be fully contained within the thoracic contour')
    points = heart + thorax
    candidates = [region for region in regions if all(
        region['bounds'][0] <= x <= region['bounds'][2]
        and region['bounds'][1] <= y <= region['bounds'][3] for x, y in points
    )]
    if not candidates and image_size and all(0 <= x < image_size[0] and 0 <= y < image_size[1] for x, y in points):
        heart_area = float(polygon_area(heart))
        thoracic_area = float(polygon_area(thorax))
        if not 0 < heart_area < thoracic_area:
            raise ValueError('The cardiac contour must have positive area smaller than the thoracic contour')
        return {'heart_pixels2': heart_area, 'thorax_pixels2': thoracic_area,
                'cardiothoracic_area_ratio': heart_area / thoracic_area,
                'calibration': None, 'source': 'Manual contours in original image coordinates', 'verified': False}
    if len(candidates) != 1:
        raise ValueError('Both contours must lie inside one unambiguous calibrated region')
    region = candidates[0]
    sx, sy = validated_spacing(region)
    heart_area = polygon_area(heart) * sx * sy
    thoracic_area = polygon_area(thorax) * sx * sy
    if not 0 < heart_area < thoracic_area:
        raise ValueError('The cardiac contour must have positive area smaller than the thoracic contour')
    return {'heart_mm2': heart_area, 'thorax_mm2': thoracic_area,
            'cardiothoracic_area_ratio': heart_area / thoracic_area, 'calibration': region,
            'source': 'Manual contours in original DICOM coordinates', 'verified': False}
