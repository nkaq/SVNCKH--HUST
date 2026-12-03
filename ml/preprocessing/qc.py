"""
Module: ml/preprocessing/qc.py
Mục đích: Lớp kiểm soát chất lượng tín hiệu (Quality Control - QC Layer).

Giả định timebase (PROPOSED, chưa được EE2/MS2 phê duyệt chính thức):
  - sample_index: uint32 [0, 2^32-1] (tràn tại 2^32), timestamp_us: uint64 [0, 2^64-1] đơn điệu.
  - Schema gói tin EE2 -> IT2 chính thức: PENDING cross-team agreement.

Chính sách QC timebase (V0.2-PROPOSED):
  - Duplicate timestamp/sample_index, timestamp đi lùi, reboot/reset, đổi session  -> window KHÔNG hợp lệ.
  - Mất mẫu (gap):
      * chưa có chính sách min_coverage (None)  -> window KHÔNG hợp lệ (QC_FAILED_GAP).
      * có min_coverage và coverage >= min_coverage -> window hợp lệ nhưng status = QC_WARNING_GAP
        (KHÔNG BAO GIỜ trả VALID mơ hồ), cờ contiguous=False.
      * coverage < min_coverage -> QC_FAILED_COVERAGE.
    Lưu ý: các feature phổ (F16-F24, F33, F34, F50) giả định lấy mẫu liên tục; cửa sổ có gap
    chỉ nên dùng cho các feature phổ khi đã có chính sách xử lý gap được phê duyệt (PENDING).
"""

import numpy as np
from numbers import Real

# Các mã trạng thái QC chuẩn
QC_VALID = "VALID"
QC_FAILED_NAN = "QC_FAILED_NAN"
QC_FAILED_INF = "QC_FAILED_INF"
QC_FAILED_EMPTY = "QC_FAILED_EMPTY"
QC_CLIPPING = "QC_CLIPPING"
QC_STALE_SIGNAL = "STALE_INPUT"
QC_INSUFFICIENT_LEN = "INSUFFICIENT_SAMPLES"
QC_GAP_DETECTED = "GAP_DETECTED"
QC_BACKWARD_TIME = "BACKWARD_TIMESTAMP"
QC_DUPLICATE_SAMPLE = "DUPLICATE_SAMPLE"
QC_RESET_DETECTED = "REBOOT_OR_RESET_DETECTED"
QC_SESSION_CHANGED = "SESSION_CHANGED_BOUNDARY"
QC_FAILED_LENGTH_MISMATCH = "QC_FAILED_LENGTH_MISMATCH"
QC_FAILED_MISSING_METADATA = "QC_FAILED_MISSING_METADATA"

# Trạng thái cấp window của timebase
QC_MISSING_TIMEBASE_DATA = "MISSING_TIMEBASE_DATA"
QC_FAILED_TIMEBASE = "QC_FAILED_TIMEBASE"      # duplicate / backward / reset / đổi session
QC_FAILED_GAP = "QC_FAILED_GAP"                # có gap, chưa có chính sách min_coverage
QC_WARNING_GAP = "QC_WARNING_GAP"              # có gap nhưng coverage >= min_coverage
QC_FAILED_COVERAGE = "QC_FAILED_COVERAGE"      # coverage < min_coverage

# Firmware EE2 uint32_t rollover
UINT32_MODULO = 4294967296  # 2^32
UINT32_MAX = UINT32_MODULO - 1
UINT64_MAX = (1 << 64) - 1


def _as_sequence(values, field_name):
    if not isinstance(values, (list, tuple, range, np.ndarray)):
        return None, f"INVALID_{field_name}_CONTAINER"
    if isinstance(values, np.ndarray) and values.ndim != 1:
        return None, f"INVALID_{field_name}_SHAPE"
    return values, None


def _finite_config_value(value):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (Real, np.integer, np.floating)):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return numeric if np.isfinite(numeric) else None


def _validate_unsigned_sequence(values, max_value, field_name):
    values, container_error = _as_sequence(values, field_name)
    if container_error is not None:
        return None, container_error
    integers = []
    for position, value in enumerate(values):
        if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
            return None, f"INVALID_{field_name} at position {position}: expected an unsigned integer"
        integer_value = int(value)
        if not 0 <= integer_value <= max_value:
            return None, (
                f"INVALID_{field_name} at position {position}: value {integer_value} "
                f"outside [0, {max_value}]"
            )
        integers.append(integer_value)
    return integers, None


def _validate_session_id(session_id, expected_length):
    if isinstance(session_id, str):
        return bool(session_id.strip())
    if isinstance(session_id, (int, np.integer)) and not isinstance(session_id, (bool, np.bool_)):
        return True
    if not isinstance(session_id, (list, tuple, np.ndarray)):
        return False
    if isinstance(session_id, np.ndarray) and session_id.ndim != 1:
        return False
    for value in session_id:
        if isinstance(value, str):
            if not value.strip():
                return False
        elif not isinstance(value, (int, np.integer)) or isinstance(value, (bool, np.bool_)):
            return False
    return len(session_id) == expected_length


def _coerce_signal_vector(signal):
    if signal is None or isinstance(signal, (str, bytes, dict)):
        return None, "INVALID_SIGNAL_TYPE"
    if isinstance(signal, np.ndarray):
        if signal.ndim != 1 or signal.dtype.kind in "bcSUV":
            return None, "INVALID_SIGNAL_SHAPE" if signal.ndim != 1 else "INVALID_SIGNAL_TYPE"
        elements = signal
    else:
        try:
            elements = list(signal)
        except (TypeError, ValueError, OverflowError):
            return None, "INVALID_SIGNAL_TYPE"
        if any(
            isinstance(value, (bool, np.bool_))
            or not isinstance(value, (Real, np.integer, np.floating))
            for value in elements
        ):
            return None, "INVALID_SIGNAL_TYPE"
    try:
        raw = np.asarray(elements)
    except (TypeError, ValueError, OverflowError):
        return None, "INVALID_SIGNAL_TYPE"
    if raw.ndim != 1:
        return None, "INVALID_SIGNAL_SHAPE"
    if raw.dtype.kind in "bcSUV":
        return None, "INVALID_SIGNAL_TYPE"
    if raw.dtype.kind == "O" and any(
        isinstance(value, (bool, np.bool_)) or not isinstance(value, (Real, np.integer, np.floating))
        for value in elements
    ):
        return None, "INVALID_SIGNAL_TYPE"
    try:
        return np.asarray(raw, dtype=float), None
    except (TypeError, ValueError, OverflowError):
        return None, "INVALID_SIGNAL_TYPE"


def check_signal_qc(signal, min_samples=64, clipping_limit=None, stale_threshold=1e-6):
    """Kiểm tra chất lượng tín hiệu cảm biến vật lý."""
    if isinstance(min_samples, (bool, np.bool_)) or not isinstance(min_samples, (int, np.integer)) or min_samples < 0:
        raise ValueError("min_samples phải là số nguyên không âm")
    if clipping_limit is not None:
        clipping_limit = _finite_config_value(clipping_limit)
        if clipping_limit is None or clipping_limit <= 0:
            raise ValueError("clipping_limit phải là số hữu hạn dương hoặc None")
    stale_threshold = _finite_config_value(stale_threshold)
    if stale_threshold is None or stale_threshold < 0:
        raise ValueError("stale_threshold phải là số hữu hạn không âm")

    data, error = _coerce_signal_vector(signal)
    if error is not None:
        if signal is None:
            return False, QC_FAILED_EMPTY, None
        return False, f"QC_FAILED_INVALID_SIGNAL ({error})", None

    if data.size == 0:
        return False, QC_FAILED_EMPTY, None

    if data.size < min_samples:
        return False, f"{QC_INSUFFICIENT_LEN} (Có {data.size}, cần >= {min_samples})", None

    if np.any(np.isnan(data)):
        return False, QC_FAILED_NAN, None

    if np.any(np.isinf(data)):
        return False, QC_FAILED_INF, None

    # Kiểm tra flatline theo ngưỡng legacy mà không bình phương trực tiếp biên độ.
    scale = float(np.max(np.abs(data)))
    if scale == 0:
        return False, f"{QC_STALE_SIGNAL} (std=0 < {stale_threshold})", None
    normalized = data / scale
    std_normalized = float(np.std(normalized))
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        stale = std_normalized == 0 or scale <= stale_threshold / std_normalized
    if stale:
        return False, f"{QC_STALE_SIGNAL} (std < {stale_threshold})", None

    # Kiểm tra clipping nếu có cấu hình
    if clipping_limit is not None:
        if scale >= (clipping_limit * 0.99):
            return False, f"{QC_CLIPPING} (Biên độ {scale:.2f} chạm ngưỡng xén {clipping_limit:.2f})", data

    return True, QC_VALID, data


def evaluate_timebase_qc(sample_indices, timestamps_us, session_id=None,
                         min_coverage=None, rollover_modulo=UINT32_MODULO):
    """
    Đánh giá toàn vẹn timebase của một window. Trả về dict:
      status          : mã trạng thái cấp window (QC_VALID / QC_WARNING_GAP / QC_FAILED_*)
      is_valid        : True chỉ khi window được phép dùng để trích feature
      events          : danh sách sự kiện chi tiết
      missing_samples : số mẫu bị mất (gap)
      coverage        : N_nhận / (N_nhận + missing_samples), None nếu không tính được
      contiguous      : True nếu không có gap
      session_changed : True nếu window vượt qua ranh giới session/reboot

    min_coverage: ngưỡng coverage tối thiểu (0 < x <= 1) để chấp nhận window có gap.
                  None = chưa có chính sách -> mọi gap đều làm window không hợp lệ.
                  (Giá trị cụ thể là PENDING, không có default.)
    """
    if min_coverage is not None:
        min_coverage = _finite_config_value(min_coverage)
        if min_coverage is None or not 0.0 < min_coverage <= 1.0:
            raise ValueError("min_coverage phải nằm trong (0, 1] hoặc None")
    if (
        isinstance(rollover_modulo, (bool, np.bool_))
        or not isinstance(rollover_modulo, (int, np.integer))
        or not 2 <= rollover_modulo <= UINT32_MODULO
    ):
        raise ValueError("rollover_modulo phải là số nguyên trong [2, 2^32]")

    def _result(status, is_valid, events, missing=0, coverage=None, contiguous=False, session_changed=False):
        return {
            "status": status,
            "is_valid": is_valid,
            "events": events,
            "missing_samples": missing,
            "coverage": coverage,
            "contiguous": contiguous,
            "session_changed": session_changed,
        }

    if sample_indices is None or timestamps_us is None:
        return _result(QC_MISSING_TIMEBASE_DATA, False, [QC_MISSING_TIMEBASE_DATA])

    sample_indices, index_container_error = _as_sequence(sample_indices, "SAMPLE_INDEX")
    timestamps_us, timestamp_container_error = _as_sequence(timestamps_us, "TIMESTAMP")
    if index_container_error is not None:
        return _result(QC_FAILED_TIMEBASE, False, [index_container_error])
    if timestamp_container_error is not None:
        return _result(QC_FAILED_TIMEBASE, False, [timestamp_container_error])
    idx, index_error = _validate_unsigned_sequence(sample_indices, UINT32_MAX, "SAMPLE_INDEX")
    if index_error is not None:
        return _result(QC_FAILED_TIMEBASE, False, [index_error])
    ts, timestamp_error = _validate_unsigned_sequence(timestamps_us, UINT64_MAX, "TIMESTAMP")
    if timestamp_error is not None:
        return _result(QC_FAILED_TIMEBASE, False, [timestamp_error])
    if len(sample_indices) != len(timestamps_us):
        return _result(QC_FAILED_LENGTH_MISMATCH, False, [QC_FAILED_LENGTH_MISMATCH])

    N = len(sample_indices)
    if N == 0:
        return _result(QC_FAILED_TIMEBASE, False, ["EMPTY_TIMEBASE_WINDOW"], 0, 0.0, False)

    if not _validate_session_id(session_id, N):
        if session_id is None:
            return _result(QC_FAILED_MISSING_METADATA, False, [QC_FAILED_MISSING_METADATA])
        session_is_array = isinstance(session_id, (list, tuple)) or (
            isinstance(session_id, np.ndarray) and session_id.ndim == 1
        )
        if session_is_array and len(session_id) != N:
            event = f"{QC_FAILED_LENGTH_MISMATCH} (session_id có {len(session_id)} phần tử, cần {N})"
            return _result(QC_FAILED_LENGTH_MISMATCH, False, [event])
        return _result(QC_FAILED_MISSING_METADATA, False, ["INVALID_SESSION_ID"])

    if N == 1:
        return _result(QC_VALID, True, [QC_VALID], 0, 1.0, True)

    events = []
    missing_samples = 0
    hard_fail = False        # duplicate / backward / reset / session change / thiếu metadata
    session_changed = False

    has_session_array = isinstance(session_id, (list, tuple, np.ndarray))

    for i in range(1, N):
        # 0. Kiểm tra thay đổi session / reboot: window không được chạy xuyên ranh giới
        session_jump = False
        if has_session_array and session_id[i] != session_id[i - 1]:
            events.append(f"{QC_SESSION_CHANGED} (Session {session_id[i-1]} -> {session_id[i]} tại vị trí {i})")
            session_jump = True
            session_changed = True
            hard_fail = True

        # 1. Kiểm tra timestamp_us
        dt_us = ts[i] - ts[i - 1]
        if dt_us < 0:
            if session_jump:
                events.append(f"SESSION_RESET_TIMESTAMP tại vị trí {i}")
            else:
                events.append(f"{QC_BACKWARD_TIME} tại vị trí {i} (dt={dt_us}us)")
                hard_fail = True
        elif dt_us == 0:
            # Timestamp trùng lặp: timebase không còn đơn điệu nghiêm ngặt -> không hợp lệ
            events.append(f"{QC_DUPLICATE_SAMPLE} timestamp tại vị trí {i}")
            hard_fail = True

        # 2. Kiểm tra chuỗi 32-bit sample_index
        idx_diff = (idx[i] - idx[i - 1]) % rollover_modulo
        if idx_diff == 1:
            pass  # Bình thường liên tục (kể cả qua rollover uint32)
        elif idx_diff == 0:
            events.append(f"{QC_DUPLICATE_SAMPLE} sample_index={idx[i]}")
            hard_fail = True
        elif 1 < idx_diff < (rollover_modulo // 2):
            gap_len = idx_diff - 1
            missing_samples += gap_len
            events.append(f"{QC_GAP_DETECTED} ({gap_len} mẫu mất giữa {idx[i-1]} và {idx[i]})")
        else:
            # Nhảy lùi/nhảy lớn bất thường: reboot hoặc reset
            if session_jump:
                events.append(f"SESSION_RESET_INDEX tại vị trí {i}")
            else:
                events.append(f"{QC_RESET_DETECTED} giữa {idx[i-1]} và {idx[i]}")
            hard_fail = True

    coverage = N / float(N + missing_samples)
    contiguous = missing_samples == 0

    if hard_fail:
        status, is_valid = QC_FAILED_TIMEBASE, False
    elif contiguous:
        status, is_valid = QC_VALID, True
        events.append(QC_VALID)
    elif min_coverage is None:
        status, is_valid = QC_FAILED_GAP, False
    elif coverage < float(min_coverage):
        status, is_valid = QC_FAILED_COVERAGE, False
    else:
        status, is_valid = QC_WARNING_GAP, True

    return _result(status, is_valid, events, missing_samples, coverage, contiguous, session_changed)


def check_timebase_qc(sample_indices, timestamps_us, session_id=None, rollover_modulo=UINT32_MODULO,
                      min_coverage=None):
    """
    Giao diện rút gọn (tương thích ngược): trả về (is_valid, events, missing_samples).
    Dùng evaluate_timebase_qc() để lấy thêm status/coverage/contiguous.
    """
    r = evaluate_timebase_qc(sample_indices, timestamps_us, session_id=session_id,
                             min_coverage=min_coverage, rollover_modulo=rollover_modulo)
    return r["is_valid"], r["events"], r["missing_samples"]
