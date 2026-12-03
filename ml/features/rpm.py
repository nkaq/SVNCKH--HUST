"""
Module: ml/features/rpm.py
Mục đích: Tính toán 6 đặc trưng tốc độ vòng quay (F35 - F40) theo PROPOSED CONTRACT V0.2.
Đặc tả:
  - F35: Time-weighted Mean RPM
  - F36: Time-weighted Median RPM (trọng số Δt giữa các xung; KHÔNG phải median theo số xung)
  - F37: Population Std of RPM (Yêu cầu >= 3 xung, không trả 0 VALID khi thiếu xung)
  - F38: Min RPM
  - F39: Max RPM
  - F40: Coefficient of Variation (CV = Std / Mean)
"""

import numpy as np

from ._numeric import finite_scalar, finite_vector, rescale_finite


def _not_computable_rpm_features(message):
    result = {}
    for i in range(35, 41):
        fid = f"F{i:02d}"
        result[fid] = None
        result[f"{fid}_STATUS"] = message
    return result


def _time_weighted_median(values, weights):
    """
    Median có trọng số thời gian: giá trị nhỏ nhất mà tổng trọng số (Δt) của các khoảng có RPM <= giá trị đó
    đạt >= 50% tổng trọng số. Nếu đúng 50% thì lấy trung bình với giá trị kế tiếp
    (khi mọi trọng số bằng nhau, kết quả trùng median thông thường).
    """
    values = np.asarray(values, dtype=float)
    weights = np.asarray(weights, dtype=float)
    order = np.argsort(values, kind="stable")
    v = values[order]
    cum = np.cumsum(weights[order])
    total = float(np.sum(weights[order]))
    half = 0.5 * total
    tol = 1e-12 * total
    idx = int(np.argmax(cum >= half - tol))
    if idx < len(v) - 1 and abs(cum[idx] - half) <= tol:
        return float(v[idx] + 0.5 * (v[idx + 1] - v[idx]))
    return float(v[idx])


def extract_rpm_features(pulse_timestamps_sec, pulses_per_rev=None):
    """
    Trích xuất F35 đến F40 từ mảng thời điểm ghi nhận xung.
    Yêu cầu rõ ràng pulses_per_rev, không tự ý chọn mặc định = 1.
    """
    res = {}
    pulses_per_rev_value = finite_scalar(pulses_per_rev)
    if pulses_per_rev_value is None:
        return _not_computable_rpm_features(
            "NOT_COMPUTABLE (pulses_per_revolution phải là số nguyên dương hữu hạn)"
        )
    if pulses_per_rev_value <= 0 or not pulses_per_rev_value.is_integer():
        return _not_computable_rpm_features(
            "NOT_COMPUTABLE (pulses_per_revolution phải là số nguyên dương hữu hạn)"
        )

    t = finite_vector(pulse_timestamps_sec)
    if t is None:
        return _not_computable_rpm_features(
            "NOT_COMPUTABLE (Timestamp phải là mảng một chiều hữu hạn dạng số)"
        )
    if len(t) < 2:
        return _not_computable_rpm_features("NOT_COMPUTABLE (Cần tối thiểu 2 xung để tính chu kỳ dt)")

    with np.errstate(over="ignore", invalid="ignore"):
        dt = np.diff(t)
    if not np.all(np.isfinite(dt)) or np.any(dt <= 0):
        msg = "NOT_COMPUTABLE (Khoảng thời gian xung dt không hữu hạn, <= 0 hoặc đi ngược)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    # Tốc độ tức thời giữa các xung: RPM = (60.0 / pulses_per_rev) / dt
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        inst_rpms = (60.0 / pulses_per_rev_value) / dt
    if not np.all(np.isfinite(inst_rpms)):
        return _not_computable_rpm_features("NOT_COMPUTABLE (RPM tức thời không hữu hạn)")

    time_scale = float(np.max(dt))
    normalized_weights = dt / time_scale
    weight_total = float(np.sum(normalized_weights))
    if not np.isfinite(weight_total) or weight_total <= 0:
        return _not_computable_rpm_features("NOT_COMPUTABLE (Tổng trọng số thời gian không hữu hạn)")

    rpm_scale = float(np.max(inst_rpms))
    normalized_rpm = inst_rpms / rpm_scale
    mean_normalized = float(np.sum(normalized_rpm * normalized_weights) / weight_total)
    mean_rpm = rescale_finite(mean_normalized, rpm_scale)
    median_rpm = _time_weighted_median(inst_rpms, normalized_weights)
    if mean_rpm is None or median_rpm is None:
        return _not_computable_rpm_features("NOT_COMPUTABLE (RPM trung bình/trung vị không hữu hạn)")

    res["F35"] = mean_rpm
    res["F35_STATUS"] = "VALID"

    # F36: Time-weighted Median RPM (trọng số = dt từng khoảng giữa hai xung, cùng cơ sở với F35/F37)
    res["F36"] = median_rpm
    res["F36_STATUS"] = "VALID"

    # F37: Population Std (Cần ít nhất 3 xung -> 2 chu kỳ dt)
    if len(inst_rpms) < 2:
        res["F37"] = None
        res["F37_STATUS"] = "NOT_COMPUTABLE (Cần tối thiểu >= 3 xung để tính độ lệch chuẩn)"
    else:
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
            weighted_var_normalized = (
                np.sum(((normalized_rpm - mean_normalized) ** 2) * normalized_weights)
                / weight_total
            )
        std_normalized = float(np.sqrt(max(0.0, weighted_var_normalized)))
        pop_std = rescale_finite(std_normalized, rpm_scale)
        if np.isfinite(weighted_var_normalized) and pop_std is not None:
            res["F37"] = pop_std
            res["F37_STATUS"] = "VALID"
        else:
            res["F37"] = None
            res["F37_STATUS"] = "NOT_COMPUTABLE (Phương sai RPM không hữu hạn)"

    # F38: Min RPM
    res["F38"] = float(np.min(inst_rpms))
    res["F38_STATUS"] = "VALID"

    # F39: Max RPM
    res["F39"] = rpm_scale
    res["F39_STATUS"] = "VALID"

    # F40: Coefficient of Variation (CV = Std / Mean)
    if len(inst_rpms) < 2:
        res["F40"] = None
        res["F40_STATUS"] = "NOT_COMPUTABLE (Thiếu số xung để tính CV)"
    elif mean_rpm > 1e-3:
        if res["F37"] is None:
            res["F40"] = None
            res["F40_STATUS"] = "NOT_COMPUTABLE (Không tính được độ lệch chuẩn RPM)"
        else:
            with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
                cv = float(std_normalized / mean_normalized)
            if np.isfinite(cv):
                res["F40"] = cv
                res["F40_STATUS"] = "VALID"
            else:
                res["F40"] = None
                res["F40_STATUS"] = "NOT_COMPUTABLE (CV RPM không hữu hạn)"
    else:
        res["F40"] = None
        res["F40_STATUS"] = "NOT_COMPUTABLE (Mean RPM quá nhỏ <= 1e-3)"

    return res
