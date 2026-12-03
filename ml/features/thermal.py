"""
Module: ml/features/thermal.py
Mục đích: Tính toán 8 đặc trưng nhiệt độ (F41 - F48) theo PROPOSED CONTRACT V0.2.
Đơn vị chuẩn:
  - F41, F42, F44, F45: °C
  - F46: %RH
  - F43, F47: °C/min (Hồi quy độ dốc nhân 60.0)
  - F48: %RH/min (Hồi quy độ dốc nhân 60.0)
"""

import numpy as np


def _check_thermal_samples(samples, min_len=1, val_range=(-40.0, 200.0)):
    if samples is None:
        return False, "NOT_COMPUTABLE (Dữ liệu nhiệt độ rỗng/None)"
    try:
        arr = np.asarray(samples, dtype=float)
    except Exception:
        return False, "NOT_COMPUTABLE (Không thể chuyển sang số thực)"

    if arr.ndim != 1:
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_SHAPE)"
    if len(arr) < min_len:
        return False, f"NOT_COMPUTABLE (Số mẫu {len(arr)} < {min_len})"
    if np.any(np.isnan(arr)):
        return False, "NOT_COMPUTABLE (Dữ liệu chứa NaN)"
    if np.any(np.isinf(arr)):
        return False, "NOT_COMPUTABLE (Dữ liệu chứa Inf)"
    if np.any(arr < val_range[0]) or np.any(arr > val_range[1]):
        return False, f"NOT_COMPUTABLE (Nhiệt độ ngoài dải vật lý [{val_range[0]}, {val_range[1]}])"

    return True, arr


def _compute_linear_slope_per_minute(y_vals, timestamps_sec):
    try:
        t = np.asarray(timestamps_sec, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return None, "NOT_COMPUTABLE (INVALID_TIMEBASE)"
    if t.ndim != 1 or t.size < 2 or not np.all(np.isfinite(t)):
        return None, "NOT_COMPUTABLE (INVALID_TIMEBASE)"
    if t.size != len(y_vals):
        return None, "NOT_COMPUTABLE (LENGTH_MISMATCH)"
    if np.any(t[1:] <= t[:-1]):
        return None, "NOT_COMPUTABLE (INVALID_TIMEBASE)"
    y = np.asarray(y_vals, dtype=float)

    # Hồi quy tuyến tính bậc 1: y = a*t + b (slope tính theo giây)
    p = np.polyfit(t, y, 1)
    slope_per_sec = float(p[0])
    # Đổi sang đơn vị chuẩn theo phút: nhân 60.0
    slope_per_min = float(slope_per_sec * 60.0)
    return slope_per_min, "VALID"


def compute_motor_thermal_features(temp_motor_samples, timestamps_sec=None):
    """Tính F41 -> F44 từ cảm biến PT100 + MAX31865."""
    res = {}
    ok, data = _check_thermal_samples(temp_motor_samples, min_len=1, val_range=(-20.0, 180.0))
    if not ok:
        for f in ["F41", "F42", "F43", "F44"]:
            res[f] = None
            res[f"{f}_STATUS"] = data
        return res

    # F41: Median Motor Temp
    res["F41"] = float(np.median(data))
    res["F41_STATUS"] = "VALID"

    # F42: Max Motor Temp
    res["F42"] = float(np.max(data))
    res["F42_STATUS"] = "VALID"

    # F43: Heating Slope (°C/min)
    slope_min, s_slope = _compute_linear_slope_per_minute(data, timestamps_sec)
    res["F43"] = slope_min
    res["F43_STATUS"] = s_slope

    # F44: Motor Temp Std (Yêu cầu > 1 mẫu, không trả 0 VALID khi chỉ có 1 mẫu)
    if len(data) > 1:
        res["F44"] = float(np.std(data))
        res["F44_STATUS"] = "VALID"
    else:
        res["F44"] = None
        res["F44_STATUS"] = "NOT_COMPUTABLE (Cần > 1 mẫu nhiệt độ để tính độ lệch chuẩn)"

    return res


def compute_ambient_features(ambient_temp_samples, ambient_humidity_samples, timestamps_sec=None):
    """Tính F45 -> F48 từ cảm biến DHT22."""
    res = {}
    ok_t, data_t = _check_thermal_samples(ambient_temp_samples, min_len=1, val_range=(-40.0, 80.0))
    ok_h, data_h = _check_thermal_samples(ambient_humidity_samples, min_len=1, val_range=(0.0, 100.0))

    if not ok_t:
        res["F45"], res["F45_STATUS"] = None, data_t
        res["F47"], res["F47_STATUS"] = None, data_t
    else:
        # F45: Median Ambient Temp
        res["F45"] = float(np.median(data_t))
        res["F45_STATUS"] = "VALID"
        # F47: Ambient Temp Slope (°C/min)
        slope_t, st_t = _compute_linear_slope_per_minute(data_t, timestamps_sec)
        res["F47"] = slope_t
        res["F47_STATUS"] = st_t

    if not ok_h:
        res["F46"], res["F46_STATUS"] = None, data_h
        res["F48"], res["F48_STATUS"] = None, data_h
    else:
        # F46: Median Ambient Humidity
        res["F46"] = float(np.median(data_h))
        res["F46_STATUS"] = "VALID"
        # F48: Ambient Humidity Slope (%RH/min)
        slope_h, st_h = _compute_linear_slope_per_minute(data_h, timestamps_sec)
        res["F48"] = slope_h
        res["F48_STATUS"] = st_h

    return res
