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
    if pulses_per_rev is None or pulses_per_rev <= 0:
        msg = "NOT_COMPUTABLE (Thiếu cấu hình pulses_per_revolution hoặc giá trị <= 0)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    if pulse_timestamps_sec is None or len(pulse_timestamps_sec) < 2:
        msg = "NOT_COMPUTABLE (Cần tối thiểu 2 xung để tính chu kỳ dt)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    t = np.asarray(pulse_timestamps_sec, dtype=float)
    dt = np.diff(t)
    if np.any(dt <= 0):
        msg = "NOT_COMPUTABLE (Khoảng thời gian xung dt <= 0 hoặc đi ngược)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    # Tốc độ tức thời giữa các xung: RPM = (60.0 / pulses_per_rev) / dt
    inst_rpms = (60.0 / float(pulses_per_rev)) / dt
    total_time = float(np.sum(dt))

    if total_time <= 0:
        msg = "NOT_COMPUTABLE (Tổng thời gian chu kỳ xung <= 0)"
        for i in range(35, 41):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = msg
        return res

    # F35: Time-weighted Mean RPM
    mean_rpm = float(np.sum(inst_rpms * dt) / total_time)
    res["F35"] = mean_rpm
    res["F35_STATUS"] = "VALID"

    # F36: Time-weighted Median RPM (trọng số = dt từng khoảng giữa hai xung, cùng cơ sở với F35/F37)
    res["F36"] = _time_weighted_median(inst_rpms, dt)
    res["F36_STATUS"] = "VALID"

    # F37: Population Std (Cần ít nhất 3 xung -> 2 chu kỳ dt)
    if len(inst_rpms) < 2:
        res["F37"] = None
        res["F37_STATUS"] = "NOT_COMPUTABLE (Cần tối thiểu >= 3 xung để tính độ lệch chuẩn)"
    else:
        weighted_var = np.sum(((inst_rpms - mean_rpm) ** 2) * dt) / total_time
        pop_std = float(np.sqrt(max(0.0, weighted_var)))
        res["F37"] = pop_std
        res["F37_STATUS"] = "VALID"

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
        pop_std = res["F37"]
        res["F40"] = float(pop_std / mean_rpm)
        res["F40_STATUS"] = "VALID"
    else:
        res["F40"] = None
        res["F40_STATUS"] = "NOT_COMPUTABLE (Mean RPM quá nhỏ <= 1e-3)"

    return res
