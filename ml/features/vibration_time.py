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


def _check_valid_signal(signal, min_len=64):
    if signal is None:
        return False, "NOT_COMPUTABLE (Tín hiệu rỗng/None)"
    try:
        arr = np.asarray(signal, dtype=float)
    except Exception:
        return False, "NOT_COMPUTABLE (Không thể chuyển sang mảng số thực)"

    if arr.ndim != 1:
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_SHAPE)"
    if len(arr) < min_len:
        return False, f"NOT_COMPUTABLE (Số mẫu {len(arr)} < {min_len})"
    if np.any(np.isnan(arr)):
        return False, "NOT_COMPUTABLE (Tín hiệu chứa NaN)"
    if np.any(np.isinf(arr)):
        return False, "NOT_COMPUTABLE (Tín hiệu chứa Inf)"

    return True, arr


def compute_axis_rms(signal):
    ok, data = _check_valid_signal(signal)
    if not ok:
        return None, data
    x_dyn = data - np.mean(data)
    val = float(np.sqrt(np.mean(x_dyn**2)))
    return val, "VALID"


def compute_axis_peak(signal):
    ok, data = _check_valid_signal(signal)
    if not ok:
        return None, data
    x_dyn = data - np.mean(data)
    val = float(np.max(np.abs(x_dyn)))
    return val, "VALID"


def compute_axis_crest(peak_val, rms_val):
    if peak_val is None or rms_val is None:
        return None, "NOT_COMPUTABLE (Thiếu Peak hoặc RMS)"
    if rms_val <= 1e-6:
        return None, "NOT_COMPUTABLE (RMS quá nhỏ <= 1e-6)"
    return float(peak_val / rms_val), "VALID"


def compute_axis_kurtosis(signal):
    ok, data = _check_valid_signal(signal)
    if not ok:
        return None, data
    x_dyn = data - np.mean(data)
    std = float(np.std(x_dyn))
    if std <= 1e-6:
        return None, "NOT_COMPUTABLE (Độ lệch chuẩn quá nhỏ <= 1e-6)"
    kurt = float(np.mean(x_dyn**4) / (std**4))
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
        res["F04"] = float(np.sqrt(f01**2 + f02**2 + f03**2))
        res["F04_STATUS"] = "VALID"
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
        xd = x_arr - np.mean(x_arr)
        yd = y_arr - np.mean(y_arr)
        zd = z_arr - np.mean(z_arr)
        vec_mag = np.sqrt(xd**2 + yd**2 + zd**2)
        res["F08"] = float(np.max(vec_mag))
        res["F08_STATUS"] = "VALID"
    else:
        res["F08"] = None
        res["F08_STATUS"] = vector_error

    # F09, F10, F11: Crest Factor X, Y, Z
    res["F09"], res["F09_STATUS"] = compute_axis_crest(f05, f01)
    res["F10"], res["F10_STATUS"] = compute_axis_crest(f06, f02)
    res["F11"], res["F11_STATUS"] = compute_axis_crest(f07, f03)

    # F12: Vector Peak-to-Peak: max(vec_raw) - min(vec_raw)
    if aligned:
        raw_vec = np.sqrt(x_arr**2 + y_arr**2 + z_arr**2)
        res["F12"] = float(np.max(raw_vec) - np.min(raw_vec))
        res["F12_STATUS"] = "VALID"
    else:
        res["F12"] = None
        res["F12_STATUS"] = vector_error

    # F13, F14, F15: Pearson Kurtosis X, Y, Z
    res["F13"], res["F13_STATUS"] = compute_axis_kurtosis(acc_x)
    res["F14"], res["F14_STATUS"] = compute_axis_kurtosis(acc_y)
    res["F15"], res["F15_STATUS"] = compute_axis_kurtosis(acc_z)

    return res
