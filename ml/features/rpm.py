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
    total = cum[-1]
    half = 0.5 * total
    tol = 1e-12 * total
    idx = int(np.argmax(cum >= half - tol))
    if idx < len(v) - 1 and abs(cum[idx] - half) <= tol:
        return float(0.5 * (v[idx] + v[idx + 1]))
    return float(v[idx])


def extract_rpm_features(pulse_timestamps_sec, pulses_per_rev=None):
    """
    Trích xuất F35 đến F40 từ mảng thời điểm ghi nhận xung.
    Yêu cầu rõ ràng pulses_per_rev, không tự ý chọn mặc định = 1.
    """
    res = {}
    if isinstance(pulses_per_rev, (bool, np.bool_)):
        return _not_computable_rpm_features(
            "NOT_COMPUTABLE (pulses_per_revolution phải là số nguyên dương hữu hạn)"
        )
    try:
        pulses_per_rev_value = float(pulses_per_rev)
    except (TypeError, ValueError, OverflowError):
        return _not_computable_rpm_features(
            "NOT_COMPUTABLE (pulses_per_revolution phải là số nguyên dương hữu hạn)"
        )
    if (not np.isfinite(pulses_per_rev_value) or pulses_per_rev_value <= 0
            or not pulses_per_rev_value.is_integer()):
        return _not_computable_rpm_features(
            "NOT_COMPUTABLE (pulses_per_revolution phải là số nguyên dương hữu hạn)"
        )

    if pulse_timestamps_sec is None:
        return _not_computable_rpm_features("NOT_COMPUTABLE (Timestamp phải là mảng một chiều dạng số)")
    try:
        t = np.asarray(pulse_timestamps_sec, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return _not_computable_rpm_features("NOT_COMPUTABLE (Timestamp không thể chuyển đổi sang dạng số)")
    if t.ndim != 1:
        return _not_computable_rpm_features("NOT_COMPUTABLE (Timestamp phải có shape một chiều)")
    if len(t) < 2:
        return _not_computable_rpm_features("NOT_COMPUTABLE (Cần tối thiểu 2 xung để tính chu kỳ dt)")

    if not np.all(np.isfinite(t)):
        msg = "NOT_COMPUTABLE (Timestamp chứa giá trị không hữu hạn)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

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
        total_time = float(np.sum(dt))

    if not np.all(np.isfinite(inst_rpms)):
        msg = "NOT_COMPUTABLE (RPM tức thời không hữu hạn)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    if not np.isfinite(total_time) or total_time <= 0:
        msg = "NOT_COMPUTABLE (Tổng thời gian chu kỳ xung không hữu hạn hoặc <= 0)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    # F35: Time-weighted Mean RPM
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        mean_rpm = float(np.sum(inst_rpms * dt) / total_time)
    if not np.isfinite(mean_rpm):
        msg = "NOT_COMPUTABLE (RPM trung bình không hữu hạn)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    median_rpm = _time_weighted_median(inst_rpms, dt)
    if not np.isfinite(median_rpm):
        msg = "NOT_COMPUTABLE (RPM trung vị không hữu hạn)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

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
            weighted_var = np.sum(((inst_rpms - mean_rpm) ** 2) * dt) / total_time
        if np.isfinite(weighted_var):
            pop_std = float(np.sqrt(max(0.0, weighted_var)))
            if np.isfinite(pop_std):
                res["F37"] = pop_std
                res["F37_STATUS"] = "VALID"
            else:
                res["F37"] = None
                res["F37_STATUS"] = "NOT_COMPUTABLE (Độ lệch chuẩn RPM không hữu hạn)"
        else:
            res["F37"] = None
            res["F37_STATUS"] = "NOT_COMPUTABLE (Phương sai RPM không hữu hạn)"

    # F38: Min RPM
    res["F38"] = float(np.min(inst_rpms))
    res["F38_STATUS"] = "VALID"

    # F39: Max RPM
    res["F39"] = float(np.max(inst_rpms))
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
            pop_std = res["F37"]
            with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
                cv = float(pop_std / mean_rpm)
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
