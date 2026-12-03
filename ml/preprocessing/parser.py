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

from .qc import (
    check_signal_qc,
    evaluate_timebase_qc,
    QC_VALID,
    QC_FAILED_LENGTH_MISMATCH,
    QC_FAILED_MISSING_METADATA,
    QC_FAILED_TIMEBASE,
)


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
            return {"status": "PARSER_FAILED", "error": "Khung dữ liệu không phải dict"}

        # Kiểm tra provenance metadata bắt buộc (không tự ý gán giá trị mặc định)
        recording_id = raw_frame.get("recording_id")
        session_id = raw_frame.get("session_id")
        if not recording_id or session_id is None:
            return {
                "is_valid": False,
                "overall_status": QC_FAILED_MISSING_METADATA,
                "error": "Thiếu thông tin provenance bắt buộc (recording_id hoặc session_id)",
            }

        indices = raw_frame.get("sample_indices")
        ts_us = raw_frame.get("timestamps_us")

        if ts_us is None and "timestamps_ms" in raw_frame:
            # Trường legacy: quy đổi có làm tròn (tránh cắt cụt 1000.9999 -> 1000)
            ts_us = [int(round(float(t) * 1000.0)) for t in raw_frame["timestamps_ms"]]

        acc_x = raw_frame.get("acc_x")
        acc_y = raw_frame.get("acc_y")
        acc_z = raw_frame.get("acc_z")
        current = raw_frame.get("current")

        # 1. Kiểm tra Strict Length
        if indices is not None and ts_us is not None:
            n_idx = len(indices)
            if len(ts_us) != n_idx:
                return {
                    "is_valid": False,
                    "overall_status": QC_FAILED_LENGTH_MISMATCH,
                    "error": f"Lệch chiều dài giữa sample_indices ({n_idx}) và timestamps ({len(ts_us)})",
                }
            for ch_name, ch_data in [("acc_x", acc_x), ("acc_y", acc_y), ("acc_z", acc_z), ("current", current)]:
                if ch_data is not None and len(ch_data) != n_idx:
                    return {
                        "is_valid": False,
                        "overall_status": QC_FAILED_LENGTH_MISMATCH,
                        "error": f"Lệch chiều dài giữa {ch_name} ({len(ch_data)}) và sample_indices ({n_idx})",
                    }

        # 2. Kiểm tra Timebase (duplicate / gap / reset / đổi session)
        tb = evaluate_timebase_qc(indices, ts_us, session_id=session_id, min_coverage=min_coverage)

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
