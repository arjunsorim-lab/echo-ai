"""Evaluate explicitly configured, versioned fetal biometric reference models."""
import math


def validate_measurement_protocol(spec, measurement):
    """Require an exact context match for every protocol-bound reference."""
    fields = ('name', 'anatomical_view', 'cardiac_phase', 'measurement_method')
    for field in fields:
        expected = spec.get(field)
        if not expected or measurement.get(field) != expected:
            raise ValueError(f'Measurement does not match reference {field}')


def evaluate_reference(spec, *, value, units, gestational_days, biometrics):
    for field in ('source', 'population', 'version', 'approved_by'):
        if not spec.get(field):
            raise ValueError(f'Reference requires {field}')
    if spec['units'] != units or not math.isfinite(value):
        raise ValueError('Measurement does not match reference units')
    low, high = spec['gestational_days']
    if not low <= gestational_days <= high:
        raise ValueError('Gestational age is outside the reference domain')
    inputs = {**biometrics, 'gestational_days': gestational_days}
    for name, bounds in spec.get('input_ranges', {}).items():
        if name not in inputs or not bounds[0] <= inputs[name] <= bounds[1]:
            raise ValueError(f'Missing input or outside the reference domain: {name}')

    def polynomial(terms):
        result = 0.0
        for term in terms:
            product = term['coefficient']
            for name, power in term.get('powers', {}).items():
                product *= inputs[name] ** power
            result += product
        if not math.isfinite(result):
            raise ValueError('Invalid reference coefficients or inputs')
        return result

    method = spec['method']
    if method in ('normal', 'log-normal'):
        center, scale = polynomial(spec['center']), polynomial(spec['scale'])
        if scale <= 0 or (method == 'log-normal' and value <= 0):
            raise ValueError('Measurement or reference scale is outside the transform domain')
        score = ((math.log(value) if method == 'log-normal' else value) - center) / scale
    elif method == 'lms':
        shape, median, spread = (polynomial(spec[key]) for key in ('l', 'm', 's'))
        if min(median, spread, value) <= 0:
            raise ValueError('LMS requires positive median, spread and measured value')
        log_ratio = math.log(value / median)
        score = math.expm1(shape * log_ratio) / (shape * spread) if shape else log_ratio / spread
    else:
        raise ValueError('Unsupported reference method')
    if not math.isfinite(score):
        raise ValueError('Reference calculation did not produce a finite result')
    return {'z_score': score, 'source': spec['source'], 'version': spec['version'],
            'population': spec['population'], 'units': units, 'method': method,
            'gestational_days': gestational_days, 'verified': False}
