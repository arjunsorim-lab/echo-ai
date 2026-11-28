"""Manual spectral envelope sampling from explicit DICOM axes."""
import math

from .measurements import pulsatility_index, resistance_index


def waveform(points, regions):
    def covers(region):
        left, top, right, bottom = region['bounds']
        return all(left <= x <= right and top <= y <= bottom for x, y in points)

    matches = [region for region in regions if covers(region)]
    if len(matches) != 1:
        raise ValueError('Trace points must lie in one calibrated Doppler region')
    region = matches[0]
    ref_x, ref_y = region['origin_px']
    time_at_ref, speed_at_ref = region['origin_value']
    dt, dv = region['delta_xy']
    values = [(time_at_ref + (x-ref_x)*dt, speed_at_ref + (y-ref_y)*dv) for x, y in points]
    if not all(math.isfinite(v) for row in values for v in row):
        raise ValueError('Nonfinite waveform calibration')
    intervals = [right[0] - left[0] for left, right in zip(values, values[1:])]
    if any(interval <= 0 for interval in intervals):
        raise ValueError('Trace points must follow increasing acquisition time')
    speeds = [speed for _, speed in values]
    peak, end = max(speeds), speeds[-1]
    mean = sum((a + b) * interval / 2 for a, b, interval in zip(speeds, speeds[1:], intervals)) / sum(intervals)
    return {'samples': values, 'time_unit': 's', 'velocity_unit': 'cm/s',
            'peak_sampled_velocity': peak, 'terminal_sample_velocity': end,
            'mean_sampled_envelope_velocity': mean,
            'ri_candidate': resistance_index(peak, end) if peak > 0 else None,
            'pi_candidate': pulsatility_index(peak, end, mean) if peak > 0 and mean > 0 else None,
            'source': 'Manual traced points and DICOM spectral-region axes',
            'verified': False}
