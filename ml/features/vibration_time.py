"""
Module: ml/features/vibration_time.py
Mục đích: Tính toán 15 đặc trưng rung động miền thời gian (F01 - F15) theo PROPOSED CONTRACT V0.2
(PC_REFERENCE_DRAFT, chưa được duyệt liên nhóm).
Đặc tả:
  - F01, F02, F03: RMS X, Y, Z (Dynamic, zero-mean)
  - F04: Dynamic Vector RMS
  - F05, F06, F07: Peak Acceleration X, Y, Z
  - F08: Vector Peak
  - F09, F10, F11: Crest Factor X, Y, Z
  - F12: Vector Peak-to-Peak
  - F13, F14, F15: Pearson Kurtosis X, Y, Z
"""

import numpy as np

from ._numeric import centered_normalized, finite_scalar, finite_vector, rescale_finite


def _check_valid_signal(signal, min_len=64):
    if signal is None:
        return False, "NOT_COMPUTABLE (Tín hiệu rỗng/None)"
    if isinstance(signal, (str, bytes, dict)):
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_TYPE)"
    arr = finite_vector(signal)
    if arr is not None:
        if len(arr) < min_len:
            return False, f"NOT_COMPUTABLE (Số mẫu {len(arr)} < {min_len})"
        return True, arr
    try:
        raw = np.asarray(signal)
    except (TypeError, ValueError, OverflowError):
        return False, "NOT_COMPUTABLE (Không thể chuyển sang mảng số thực)"
    if raw.ndim != 1:
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_SHAPE)"
    if raw.dtype.kind in "bcSUV":
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_TYPE)"
    try:
        numeric = np.asarray(raw, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return False, "NOT_COMPUTABLE (Không thể chuyển sang mảng số thực)"
    if np.any(np.isnan(numeric)):
        return False, "NOT_COMPUTABLE (Tín hiệu chứa NaN)"
    if np.any(np.isinf(numeric)):
        return False, "NOT_COMPUTABLE (Tín hiệu chứa Inf)"
    return False, "NOT_COMPUTABLE (INVALID_SIGNAL_TYPE_OR_NONFINITE)"


def compute_axis_rms(signal):
    ok, data = _check_valid_signal(signal)
    if not ok:
        return None, data
    centered, scale, _ = centered_normalized(data)
    rms_normalized = float(np.sqrt(np.mean(centered**2)))
    val = rescale_finite(rms_normalized, scale)
    if val is None:
        return None, "NOT_COMPUTABLE (RMS không hữu hạn)"
    return val, "VALID"


def compute_axis_peak(signal):
    ok, data = _check_valid_signal(signal)
    if not ok:
        return None, data
    centered, scale, _ = centered_normalized(data)
    val = rescale_finite(float(np.max(np.abs(centered))), scale)
    if val is None:
        return None, "NOT_COMPUTABLE (Peak không hữu hạn)"
    return val, "VALID"


def compute_axis_crest(peak_val, rms_val):
    peak = finite_scalar(peak_val)
    rms = finite_scalar(rms_val)
    if peak is None or rms is None:
        return None, "NOT_COMPUTABLE (Peak hoặc RMS phải là scalar hữu hạn)"
    if peak < 0:
        return None, "NOT_COMPUTABLE (Peak không được âm)"
    if rms <= 1e-6:
        return None, "NOT_COMPUTABLE (RMS quá nhỏ <= 1e-6)"
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        value = float(peak / rms)
    if not np.isfinite(value):
        return None, "NOT_COMPUTABLE (Crest factor không hữu hạn)"
    return value, "VALID"


def compute_axis_kurtosis(signal):
    ok, data = _check_valid_signal(signal)
    if not ok:
        return None, data
    centered, scale, _ = centered_normalized(data)
    std_normalized = float(np.sqrt(np.mean(centered**2)))
    std = rescale_finite(std_normalized, scale)
    if std is None:
        return None, "NOT_COMPUTABLE (Độ lệch chuẩn không hữu hạn)"
    if std <= 1e-6 or std_normalized == 0:
        return None, "NOT_COMPUTABLE (Độ lệch chuẩn quá nhỏ <= 1e-6)"
    with np.errstate(over="ignore", invalid="ignore"):
        standardized = centered / std_normalized
        kurt = float(np.mean(standardized**4))
    if not np.isfinite(kurt):
        return None, "NOT_COMPUTABLE (Kurtosis không hữu hạn)"
    return kurt, "VALID"


def extract_vibration_time_features(acc_x, acc_y, acc_z):
    """Trích xuất chuẩn F01 đến F15."""
    res = {}

    ok_x, x_arr = _check_valid_signal(acc_x, min_len=0)
    ok_y, y_arr = _check_valid_signal(acc_y, min_len=0)
    ok_z, z_arr = _check_valid_signal(acc_z, min_len=0)
    aligned = False
    vector_error = "NOT_COMPUTABLE (INVALID_VIBRATION_AXIS)"
    if ok_x and ok_y and ok_z:
        if not x_arr.size == y_arr.size == z_arr.size:
            vector_error = "NOT_COMPUTABLE (LENGTH_MISMATCH: vibration axes)"
        elif x_arr.size < 64:
            vector_error = "NOT_COMPUTABLE (INSUFFICIENT_SAMPLES)"
        else:
            aligned = True

    # F01, F02, F03: RMS X, Y, Z
    f01, s01 = compute_axis_rms(acc_x)
    f02, s02 = compute_axis_rms(acc_y)
    f03, s03 = compute_axis_rms(acc_z)
    res["F01"], res["F01_STATUS"] = f01, s01
    res["F02"], res["F02_STATUS"] = f02, s02
    res["F03"], res["F03_STATUS"] = f03, s03

    # F04: Dynamic Vector RMS
    if aligned:
        res["F04"] = float(np.hypot(np.hypot(f01, f02), f03))
        res["F04_STATUS"] = (
            "VALID" if np.isfinite(res["F04"]) else "NOT_COMPUTABLE (Vector RMS không hữu hạn)"
        )
        if res["F04_STATUS"] != "VALID":
            res["F04"] = None
    else:
        res["F04"] = None
        res["F04_STATUS"] = vector_error

    # F05, F06, F07: Peak X, Y, Z
    f05, s05 = compute_axis_peak(acc_x)
    f06, s06 = compute_axis_peak(acc_y)
    f07, s07 = compute_axis_peak(acc_z)
    res["F05"], res["F05_STATUS"] = f05, s05
    res["F06"], res["F06_STATUS"] = f06, s06
    res["F07"], res["F07_STATUS"] = f07, s07

    # F08: Vector Peak: max(sqrt(x_dyn^2 + y_dyn^2 + z_dyn^2))
    if aligned:
        centered_axes = [centered_normalized(axis)[:2] for axis in (x_arr, y_arr, z_arr)]
        scale = max(axis_scale for _, axis_scale in centered_axes)
        if scale == 0.0:
            vec_peak_normalized = 0.0
        else:
            xd, yd, zd = (
                centered * (axis_scale / scale)
                for centered, axis_scale in centered_axes
            )
            vec_mag = np.hypot(np.hypot(xd, yd), zd)
            vec_peak_normalized = float(np.max(vec_mag))
        res["F08"] = rescale_finite(vec_peak_normalized, scale)
        res["F08_STATUS"] = (
            "VALID" if res["F08"] is not None else "NOT_COMPUTABLE (Vector peak không hữu hạn)"
        )
    else:
        res["F08"] = None
        res["F08_STATUS"] = vector_error

    # F09, F10, F11: Crest Factor X, Y, Z
    res["F09"], res["F09_STATUS"] = compute_axis_crest(f05, f01)
    res["F10"], res["F10_STATUS"] = compute_axis_crest(f06, f02)
    res["F11"], res["F11_STATUS"] = compute_axis_crest(f07, f03)

    # F12: Vector Peak-to-Peak: max(vec_raw) - min(vec_raw)
    if aligned:
        scale = max(float(np.max(np.abs(axis))) for axis in (x_arr, y_arr, z_arr))
        if scale == 0.0:
            range_normalized = 0.0
        else:
            raw_vec = np.hypot(np.hypot(x_arr / scale, y_arr / scale), z_arr / scale)
            range_normalized = float(np.max(raw_vec) - np.min(raw_vec))
        res["F12"] = rescale_finite(range_normalized, scale)
        res["F12_STATUS"] = (
            "VALID" if res["F12"] is not None else "NOT_COMPUTABLE (Vector peak-to-peak không hữu hạn)"
        )
    else:
        res["F12"] = None
        res["F12_STATUS"] = vector_error

    # F13, F14, F15: Pearson Kurtosis X, Y, Z
    res["F13"], res["F13_STATUS"] = compute_axis_kurtosis(acc_x)
    res["F14"], res["F14_STATUS"] = compute_axis_kurtosis(acc_y)
    res["F15"], res["F15_STATUS"] = compute_axis_kurtosis(acc_z)

    return res
