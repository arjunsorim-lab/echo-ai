"""Research formulas. Inputs must be verified and in consistent units."""
import math


def distance_mm(a, b, spacing):
    if not spacing or len(spacing) != 2 or min(spacing) <= 0:
        raise ValueError('Calibrated pixel spacing is required')
    return math.hypot((a[0] - b[0]) * spacing[0], (a[1] - b[1]) * spacing[1])


def cardiac_axis_degrees(vector, reference):
    if math.hypot(*vector) == 0 or math.hypot(*reference) == 0:
        raise ValueError('Non-zero vectors are required')
    return math.degrees(math.atan2(vector[0]*reference[1]-vector[1]*reference[0], vector[0]*reference[0]+vector[1]*reference[1]))


def fractional_shortening(diastolic, systolic):
    if diastolic <= 0 or systolic < 0 or systolic > diastolic:
        raise ValueError('Invalid chamber dimensions')
    return 100 * (diastolic - systolic) / diastolic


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
    if reference_sd <= 0:
        raise ValueError('Reference standard deviation must be positive')
    return (value-reference_mean)/reference_sd


def mean(values):
    if not values:
        raise ValueError('At least one value is required')
    return sum(values) / len(values)


def standard_deviation(values):
    average = mean(values)
    return math.sqrt(sum((value - average) ** 2 for value in values) / len(values))


def polygon_area(points):
    if len(points) < 3:
        raise ValueError('At least three points are required')
    return abs(sum(x1*y2-x2*y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2


def fetal_heart_rate(cycle_seconds):
    if cycle_seconds <= 0:
        raise ValueError('Cycle duration must be positive')
    return 60 / cycle_seconds


def contour_measurement(heart, thorax, regions):
    """Measure manually drawn contours sharing one calibrated image region."""
    points = heart + thorax
    candidates = [region for region in regions if all(
        region['bounds'][0] <= x <= region['bounds'][2]
        and region['bounds'][1] <= y <= region['bounds'][3] for x, y in points
    )]
    if len(candidates) != 1:
        raise ValueError('Both contours must lie inside one unambiguous calibrated region')
    region = candidates[0]
    sx, sy = region['mm_per_pixel_xy']
    heart_area = polygon_area(heart) * sx * sy
    thoracic_area = polygon_area(thorax) * sx * sy
    if not 0 < heart_area < thoracic_area:
        raise ValueError('The cardiac contour must have positive area smaller than the thoracic contour')
    return {'heart_mm2': heart_area, 'thorax_mm2': thoracic_area,
            'cardiothoracic_area_ratio': heart_area / thoracic_area, 'calibration': region,
            'source': 'Manual contours in original DICOM coordinates', 'verified': False}
