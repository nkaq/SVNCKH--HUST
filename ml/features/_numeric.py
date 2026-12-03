"""Shared finite scalar and vector validation for feature extraction."""

from numbers import Real

import numpy as np


def finite_scalar(value):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (Real, np.integer, np.floating)):
        return None
    try:
        numeric_value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return numeric_value if np.isfinite(numeric_value) else None


def finite_vector(values):
    if values is None or isinstance(values, (str, bytes, dict)):
        return None

    if isinstance(values, np.ndarray):
        if values.ndim != 1 or values.dtype.kind in "bcSUV":
            return None
        elements = values
    else:
        try:
            elements = list(values)
        except (TypeError, ValueError, OverflowError):
            return None
        if any(
            isinstance(value, (bool, np.bool_))
            or not isinstance(value, (Real, np.integer, np.floating))
            for value in elements
        ):
            return None

    if isinstance(values, np.ndarray) and values.dtype.kind == "O" and any(
        isinstance(value, (bool, np.bool_)) or not isinstance(value, (Real, np.integer, np.floating))
        for value in elements
    ):
        return None
    try:
        data = np.asarray(elements, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return None
    return data if np.all(np.isfinite(data)) else None


def centered_normalized(values):
    values = np.asarray(values, dtype=float)
    with np.errstate(over="ignore", invalid="ignore"):
        shifted = values - values[0]
    if np.all(np.isfinite(shifted)):
        scale = float(np.max(np.abs(shifted)))
        if scale == 0.0:
            return np.zeros_like(values, dtype=float), 0.0, 0.0
        normalized = shifted / scale
        mean_normalized = float(np.mean(normalized))
        return normalized - mean_normalized, scale, mean_normalized

    scale = float(np.max(np.abs(values)))
    if scale == 0.0:
        return np.zeros_like(values, dtype=float), 0.0, 0.0
    normalized = values / scale
    mean_normalized = float(np.mean(normalized))
    return normalized - mean_normalized, scale, mean_normalized


def rescale_finite(value, scale):
    with np.errstate(over="ignore", under="ignore", invalid="ignore"):
        result = float(value * scale)
    return result if np.isfinite(result) else None
