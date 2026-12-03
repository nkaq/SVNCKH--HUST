"""
Module: ml/preprocessing/parser.py
Mục đích: Reference PC-side window parser, dẫn xuất từ ngữ nghĩa timebase của EE2
          (sample_index uint32, timestamp_us uint64), kèm kiểm tra QC.

TRẠNG THÁI: PC_REFERENCE_DRAFT (V0.2-PROPOSED).
KHÔNG tuyên bố tương thích trực tiếp với EE2 PR #24/#25:
  - Đầu vào của parser này là window-level đã xử lý (mảng sample_indices[], timestamps_us[],
    acc_x/y/z[] đã quy đổi m/s^2, current[] đã quy đổi A), KHÔNG phải SamplePacket thô theo từng mẫu
    (sample_index, timestamp_us, x_raw, y_raw, z_raw, status_flags).
  - Adapter/schema EE2 -> IT2 dùng cho production: PENDING cross-team agreement.
"""

import math
from numbers import Real

import numpy as np

from .qc import (
    check_signal_qc,
    evaluate_timebase_qc,
    QC_VALID,
    QC_FAILED_LENGTH_MISMATCH,
    QC_FAILED_MISSING_METADATA,
    QC_FAILED_TIMEBASE,
    UINT64_MAX,
)


def _convert_legacy_timestamps_ms(timestamps_ms):
    if not isinstance(timestamps_ms, (list, tuple, range, np.ndarray)):
        return None, "timestamps_ms phải là dãy giá trị, không phải chuỗi văn bản"
    if isinstance(timestamps_ms, np.ndarray) and timestamps_ms.ndim != 1:
        return None, "timestamps_ms phải là dãy một chiều"

    timestamps_us = []
    position = 0
    try:
        for position, value in enumerate(timestamps_ms):
            if isinstance(value, (bool, np.bool_)) or not isinstance(
                value, (Real, np.integer, np.floating)
            ):
                return None, f"timestamps_ms không phải số hợp lệ tại vị trí {position}"
            if isinstance(value, (int, np.integer)):
                timestamp_us = int(value) * 1000
                if not 0 <= timestamp_us <= UINT64_MAX:
                    return None, f"timestamps_ms vượt miền uint64 sau quy đổi tại vị trí {position}"
                timestamps_us.append(timestamp_us)
                continue
            timestamp_ms = float(value)
            if not math.isfinite(timestamp_ms) or timestamp_ms < 0:
                return None, f"timestamps_ms không hữu hạn hoặc âm tại vị trí {position}"

            timestamp_us_float = timestamp_ms * 1000.0
            if not math.isfinite(timestamp_us_float):
                return None, f"timestamps_ms vượt miền uint64 tại vị trí {position}"

            timestamp_us = int(round(timestamp_us_float))
            if not 0 <= timestamp_us <= UINT64_MAX:
                return None, f"timestamps_ms vượt miền uint64 sau quy đổi tại vị trí {position}"
            timestamps_us.append(timestamp_us)
    except (TypeError, ValueError, OverflowError) as exc:
        return None, f"timestamps_ms không hợp lệ tại vị trí {position}: {exc}"

    return timestamps_us, None


def _is_session_metadata_valid(session_id):
    if isinstance(session_id, str):
        return bool(session_id.strip())
    if isinstance(session_id, (int, np.integer)) and not isinstance(session_id, (bool, np.bool_)):
        return True
    if isinstance(session_id, np.ndarray):
        if session_id.ndim != 1:
            return False
        values = session_id
    elif isinstance(session_id, (list, tuple)):
        values = session_id
    else:
        return False
    for value in values:
        if isinstance(value, str):
            if not value.strip():
                return False
        elif not isinstance(value, (int, np.integer)) or isinstance(value, (bool, np.bool_)):
            return False
    return True


def _sequence_length(value, field_name):
    if not isinstance(value, (list, tuple, range, np.ndarray)):
        return None, f"{field_name} phải là dãy một chiều"
    if isinstance(value, np.ndarray) and value.ndim != 1:
        return None, f"{field_name} phải là dãy một chiều"
    if field_name in ("sample_indices", "timestamps_us"):
        maximum = (1 << 32) - 1 if field_name == "sample_indices" else UINT64_MAX
        for position, element in enumerate(value):
            if (
                isinstance(element, (bool, np.bool_))
                or not isinstance(element, (int, np.integer))
                or not 0 <= int(element) <= maximum
            ):
                return None, f"{field_name} chứa phần tử ngoài miền tại vị trí {position}"
    elif isinstance(value, np.ndarray):
        if value.dtype.kind in "bcSUV":
            return None, f"{field_name} chứa phần tử không phải số"
        if value.dtype.kind == "O" and any(
            isinstance(element, (bool, np.bool_))
            or not isinstance(element, (Real, np.integer, np.floating))
            for element in value
        ):
            return None, f"{field_name} chứa phần tử không phải số"
    elif any(
        isinstance(element, (bool, np.bool_))
        or not isinstance(element, (Real, np.integer, np.floating))
        for element in value
    ):
        return None, f"{field_name} chứa phần tử không phải số"
    try:
        raw = np.asarray(value)
    except (TypeError, ValueError, OverflowError):
        return None, f"{field_name} chứa phần tử không hợp lệ"
    if raw.ndim != 1:
        return None, f"{field_name} phải là dãy một chiều"
    if raw.dtype.kind in "bcSUV":
        return None, f"{field_name} chứa phần tử không phải số"
    elif raw.dtype.kind == "O" and any(
        isinstance(element, (bool, np.bool_))
        or not isinstance(element, (Real, np.integer, np.floating))
        for element in raw
    ):
        return None, f"{field_name} chứa phần tử không phải số"
    return len(value), None


def _finite_positive_config(value):
    if isinstance(value, (bool, np.bool_)) or not isinstance(
        value, (Real, np.integer, np.floating)
    ):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return numeric if math.isfinite(numeric) and numeric > 0 else None


class TelemetryParser:
    """
    Parser window-level (reference) áp dụng kiểm tra QC toàn diện.
    Không tự ý bịa metadata (recording_id, session_id).
    Kiểm tra nghiêm ngặt chiều dài các kênh (strict length check).
    """

    def __init__(self, schema_version="0.2.0-proposed"):
        self.schema_version = schema_version

    def parse_acquisition_frame(self, raw_frame, clipping_limits=None, min_coverage=None):
        """
        raw_frame: dict window-level (schema reference, chưa phải schema EE2 được phê duyệt):
          - 'recording_id': str (bắt buộc)
          - 'session_id': str / int / list theo từng mẫu (bắt buộc)
          - 'sample_indices': list of uint32
          - 'timestamps_us': list of uint64 (hoặc 'timestamps_ms' - trường legacy, tự quy đổi)
          - 'acc_x', 'acc_y', 'acc_z': list of float (m/s^2)
          - 'current': list of float (A)
          - 'fs': float
        min_coverage: ngưỡng coverage tối thiểu để chấp nhận window có mất mẫu (PENDING, không có default).
                      None -> mọi window có gap đều is_valid=False.

        Trường kết quả quan trọng:
          - is_valid       : True chỉ khi tất cả kênh và timebase đạt QC
          - overall_status : VALID | QC_WARNING_GAP | QC_FAILED_* (không bao giờ là VALID khi có gap)
          - timebase_status, coverage, contiguous: chi tiết timebase
        """
        if not isinstance(raw_frame, dict):
            return {
                "is_valid": False,
                "overall_status": "PARSER_FAILED",
                "error": "Khung dữ liệu không phải dict",
            }

        # Kiểm tra provenance metadata bắt buộc (không tự ý gán giá trị mặc định)
        recording_id = raw_frame.get("recording_id")
        session_id = raw_frame.get("session_id")
        if not isinstance(recording_id, str) or not recording_id.strip() or not _is_session_metadata_valid(session_id):
            return {
                "is_valid": False,
                "overall_status": QC_FAILED_MISSING_METADATA,
                "error": "recording_id/session_id thiếu, sai kiểu hoặc rỗng",
            }

        indices = raw_frame.get("sample_indices")
        ts_us = raw_frame.get("timestamps_us")

        if ts_us is None and "timestamps_ms" in raw_frame:
            # Trường legacy: quy đổi có làm tròn (tránh cắt cụt 1000.9999 -> 1000)
            ts_us, conversion_error = _convert_legacy_timestamps_ms(raw_frame["timestamps_ms"])
            if conversion_error is not None:
                return {
                    "is_valid": False,
                    "overall_status": QC_FAILED_TIMEBASE,
                    "error": conversion_error,
                }

        if clipping_limits is not None and not isinstance(clipping_limits, dict):
            return {
                "is_valid": False,
                "overall_status": "PARSER_FAILED",
                "error": "clipping_limits phải là dict hoặc None",
            }
        if clipping_limits is not None:
            for name in ("acc", "current"):
                limit = clipping_limits.get(name)
                if limit is not None and _finite_positive_config(limit) is None:
                    return {
                        "is_valid": False,
                        "overall_status": "PARSER_FAILED",
                        "error": f"clipping_limits[{name!r}] phải là số hữu hạn dương hoặc None",
                    }

        acc_x = raw_frame.get("acc_x")
        acc_y = raw_frame.get("acc_y")
        acc_z = raw_frame.get("acc_z")
        current = raw_frame.get("current")

        # 1. Kiểm tra Strict Length
        if indices is not None:
            n_idx, error = _sequence_length(indices, "sample_indices")
            if error is not None:
                return {"is_valid": False, "overall_status": QC_FAILED_TIMEBASE, "error": error}
        else:
            n_idx = None
        if ts_us is not None:
            n_ts, error = _sequence_length(ts_us, "timestamps_us")
            if error is not None:
                return {"is_valid": False, "overall_status": QC_FAILED_TIMEBASE, "error": error}
        else:
            n_ts = None
        if n_idx is not None and n_ts is not None:
            if n_ts != n_idx:
                return {
                    "is_valid": False,
                    "overall_status": QC_FAILED_LENGTH_MISMATCH,
                    "error": f"Lệch chiều dài giữa sample_indices ({n_idx}) và timestamps ({n_ts})",
                }
            for ch_name, ch_data in [("acc_x", acc_x), ("acc_y", acc_y), ("acc_z", acc_z), ("current", current)]:
                if ch_data is not None:
                    n_channel, error = _sequence_length(ch_data, ch_name)
                    if error is not None:
                        return {
                            "is_valid": False,
                            "overall_status": "QC_FAILED",
                            "error": error,
                        }
                else:
                    n_channel = n_idx
                if n_channel != n_idx:
                    return {
                        "is_valid": False,
                        "overall_status": QC_FAILED_LENGTH_MISMATCH,
                        "error": f"Lệch chiều dài giữa {ch_name} ({n_channel}) và sample_indices ({n_idx})",
                    }

        # 2. Kiểm tra Timebase (duplicate / gap / reset / đổi session)
        try:
            tb = evaluate_timebase_qc(indices, ts_us, session_id=session_id, min_coverage=min_coverage)
        except ValueError as exc:
            return {
                "is_valid": False,
                "overall_status": "PARSER_FAILED",
                "error": f"Cấu hình QC không hợp lệ: {exc}",
            }

        # 3. Kiểm tra QC từng kênh tín hiệu
        clip_acc = clipping_limits.get("acc") if isinstance(clipping_limits, dict) else None
        clip_cur = clipping_limits.get("current") if isinstance(clipping_limits, dict) else None

        qc_x_ok, qc_x_st, clean_x = check_signal_qc(acc_x, min_samples=64, clipping_limit=clip_acc)
        qc_y_ok, qc_y_st, clean_y = check_signal_qc(acc_y, min_samples=64, clipping_limit=clip_acc)
        qc_z_ok, qc_z_st, clean_z = check_signal_qc(acc_z, min_samples=64, clipping_limit=clip_acc)
        qc_i_ok, qc_i_st, clean_i = check_signal_qc(current, min_samples=64, clipping_limit=clip_cur)

        signals_valid = qc_x_ok and qc_y_ok and qc_z_ok and qc_i_ok
        is_valid = bool(signals_valid and tb["is_valid"])

        if is_valid:
            # tb["status"] là QC_VALID hoặc QC_WARNING_GAP (không bao giờ ẩn gap sau nhãn VALID)
            overall_status = tb["status"]
        elif not tb["is_valid"]:
            overall_status = tb["status"] if tb["status"] != QC_VALID else QC_FAILED_TIMEBASE
        else:
            overall_status = "QC_FAILED"

        parsed_packet = {
            "recording_id": recording_id,
            "session_id": session_id,
            "is_valid": is_valid,
            "overall_status": overall_status,
            "timebase_status": tb["status"],
            "timebase_events": tb["events"],
            "missing_samples_count": tb["missing_samples"],
            "coverage": tb["coverage"],
            "contiguous": tb["contiguous"],
            "session_changed": tb["session_changed"],
            "channels": {
                "acc_x": {"data": clean_x, "status": qc_x_st},
                "acc_y": {"data": clean_y, "status": qc_y_st},
                "acc_z": {"data": clean_z, "status": qc_z_st},
                "current": {"data": clean_i, "status": qc_i_st},
            },
        }

        return parsed_packet
