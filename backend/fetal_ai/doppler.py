"""Manual spectral envelope sampling from explicit DICOM axes."""
import numpy as np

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
    points = np.asarray(points, dtype=np.float64)
    values = np.column_stack((time_at_ref + (points[:, 0] - ref_x) * dt,
                              speed_at_ref + (points[:, 1] - ref_y) * dv))
    if not np.isfinite(values).all():
        raise ValueError('Nonfinite waveform calibration')
    intervals = np.diff(values[:, 0])
    if np.any(intervals <= 0):
        raise ValueError('Trace points must follow increasing acquisition time')
    speeds = values[:, 1]
    peak, end = float(np.max(speeds)), float(speeds[-1])
    mean = float(np.sum((speeds[:-1] + speeds[1:]) * intervals / 2) / np.sum(intervals))
    return {'samples': values.tolist(), 'time_unit': 's', 'velocity_unit': 'cm/s',
            'peak_sampled_velocity': peak, 'terminal_sample_velocity': end,
            'mean_sampled_envelope_velocity': mean,
            'ri_candidate': resistance_index(peak, end) if peak > 0 else None,
            'pi_candidate': pulsatility_index(peak, end, mean) if peak > 0 and mean > 0 else None,
            'source': 'Manual traced points and DICOM spectral-region axes',
            'verified': False}
