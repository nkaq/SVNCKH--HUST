"""
Module: tests/test_qc_and_split.py
Mục đích: Kiểm thử lớp QC, Parser (32-bit / microsecond timebase, strict length) và Leakage-Safe Data Split.
"""

import numpy as np
import pytest

from ml.preprocessing.qc import (
    check_signal_qc,
    check_timebase_qc,
    evaluate_timebase_qc,
    QC_VALID,
    QC_FAILED_NAN,
    QC_CLIPPING,
    QC_STALE_SIGNAL,
    QC_BACKWARD_TIME,
    QC_DUPLICATE_SAMPLE,
    QC_GAP_DETECTED,
    QC_FAILED_GAP,
    QC_WARNING_GAP,
    QC_FAILED_COVERAGE,
    QC_FAILED_TIMEBASE,
    QC_FAILED_LENGTH_MISMATCH,
    QC_FAILED_MISSING_METADATA,
    QC_SESSION_CHANGED,
    UINT32_MODULO,
)
from ml.preprocessing.parser import TelemetryParser
from ml.preprocessing.split import leakage_safe_split
from ml.features.thermal import compute_motor_thermal_features


def test_qc_catches_nan_and_inf():
    """Kiểm tra QC bắt lỗi NaN và Inf."""
    data_nan = np.array([1.0, 2.0, np.nan, 4.0] * 20)
    is_ok, status, _ = check_signal_qc(data_nan)
    assert not is_ok
    assert status == QC_FAILED_NAN


def test_qc_catches_clipping_with_config():
    """Kiểm tra QC bắt lỗi Clipping khi có cấu hình giới hạn."""
    limit = 2.0 * 9.80665  # 2g đổi sang m/s^2
    data_clipping = np.array([0.1, -0.2, limit + 0.5, -limit] * 20)
    is_ok, status, _ = check_signal_qc(data_clipping, clipping_limit=limit)
    assert not is_ok
    assert QC_CLIPPING in status


def test_timebase_strict_length_check():
    """Kiểm tra bắt lỗi lệch độ dài mảng (Strict length mismatch)."""
    indices = [1, 2, 3, 4]
    ts_us = [1000, 2000, 3000]  # Thiếu 1 timestamp
    is_ok, events, _ = check_timebase_qc(indices, ts_us, session_id="SESS_01")
    assert not is_ok
    assert events[0] == QC_FAILED_LENGTH_MISMATCH


def test_timebase_session_change_and_reset_distinction():
    """Kiểm tra phân biệt giữa Session Change/Reboot và Rollover tự nhiên."""
    indices = [100, 101, 1, 2]  # Reboot về index 1
    ts_us = [1000000, 1001000, 100000, 101000]  # Timestamp reset
    session_ids = ["SESS_01", "SESS_01", "SESS_02", "SESS_02"]

    is_ok, events, _ = check_timebase_qc(indices, ts_us, session_id=session_ids)
    assert any(QC_SESSION_CHANGED in e for e in events)
    # Window vượt qua ranh giới session/reboot KHÔNG được coi là hợp lệ
    assert is_ok is False
    result = evaluate_timebase_qc(indices, ts_us, session_id=session_ids)
    assert result["status"] == QC_FAILED_TIMEBASE and result["session_changed"] is True


def test_timebase_session_change_invalid_even_if_index_and_time_look_continuous():
    """Đổi session nhưng index/timestamp vẫn liền mạch: vẫn không được trả hợp lệ."""
    indices = [10, 11, 12, 13]
    ts_us = [1000, 2000, 3000, 4000]
    is_ok, events, _ = check_timebase_qc(indices, ts_us, session_id=["A", "A", "B", "B"])
    assert is_ok is False
    assert any(QC_SESSION_CHANGED in e for e in events)


def test_timebase_session_array_wrong_length_is_rejected():
    """session_id dạng mảng nhưng sai độ dài không được bị bỏ qua âm thầm."""
    result = evaluate_timebase_qc([1, 2, 3, 4], [1000, 2000, 3000, 4000], session_id=["A", "A"])
    assert result["is_valid"] is False
    assert result["status"] == QC_FAILED_LENGTH_MISMATCH


def test_timebase_duplicate_timestamp_makes_window_invalid():
    """Timestamp trùng (dù sample_index vẫn tăng) -> timebase không hợp lệ."""
    indices = list(range(100, 110))
    ts_us = [i * 1000 for i in range(10)]
    ts_us[5] = ts_us[4]  # timestamp lặp
    is_ok, events, missing = check_timebase_qc(indices, ts_us, session_id="S1")
    assert is_ok is False
    assert any(QC_DUPLICATE_SAMPLE in e for e in events)
    assert missing == 0


def test_timebase_gap_without_policy_is_invalid_never_plain_valid():
    """Có mất mẫu và chưa có min_coverage -> is_valid=False, status QC_FAILED_GAP (không bao giờ 'VALID')."""
    indices = list(range(0, 50)) + list(range(53, 103))  # mất 3 mẫu (50, 51, 52)
    ts_us = [i * 1000 for i in indices]
    result = evaluate_timebase_qc(indices, ts_us, session_id="S1")
    assert result["is_valid"] is False
    assert result["status"] == QC_FAILED_GAP
    assert result["missing_samples"] == 3
    assert result["contiguous"] is False
    assert np.isclose(result["coverage"], 100 / 103)
    assert any(QC_GAP_DETECTED in e for e in result["events"])
    assert QC_VALID not in result["events"]


def test_timebase_gap_with_min_coverage_policy_gives_warning_or_failure():
    """Có min_coverage: coverage đạt -> QC_WARNING_GAP (hợp lệ nhưng không ẩn gap); không đạt -> QC_FAILED_COVERAGE."""
    indices = list(range(0, 50)) + list(range(52, 102))  # mất 2 mẫu, nhận 100 -> coverage = 100/102
    ts_us = [i * 1000 for i in indices]

    ok = evaluate_timebase_qc(indices, ts_us, session_id="S1", min_coverage=0.95)
    assert ok["is_valid"] is True
    assert ok["status"] == QC_WARNING_GAP
    assert ok["contiguous"] is False and ok["missing_samples"] == 2

    bad = evaluate_timebase_qc(indices, ts_us, session_id="S1", min_coverage=0.99)
    assert bad["is_valid"] is False
    assert bad["status"] == QC_FAILED_COVERAGE

    # Gap không cứu được các lỗi cứng: duplicate timestamp vẫn invalid dù coverage đạt
    ts_dup = list(ts_us)
    ts_dup[10] = ts_dup[9]
    hard = evaluate_timebase_qc(indices, ts_dup, session_id="S1", min_coverage=0.5)
    assert hard["is_valid"] is False and hard["status"] == QC_FAILED_TIMEBASE

    with pytest.raises(ValueError):
        evaluate_timebase_qc(indices, ts_us, session_id="S1", min_coverage=0.0)
    with pytest.raises(ValueError):
        evaluate_timebase_qc(indices, ts_us, session_id="S1", min_coverage=1.5)


def test_timebase_numpy_uint_inputs_rollover_and_backward_detection():
    """Mảng numpy uint32/uint64 (kiểu của firmware) không được gây OverflowError hay che timestamp đi lùi."""
    idx = np.arange(10, dtype=np.uint32)
    ts = (np.arange(10) * 1000).astype(np.uint64)
    assert check_timebase_qc(idx, ts, session_id="S")[0] is True

    # Rollover uint32 tự nhiên: 2^32-2, 2^32-1, 0, 1 -> liên tục, hợp lệ
    idx_roll = np.array([UINT32_MODULO - 2, UINT32_MODULO - 1, 0, 1], dtype=np.uint32)
    ts_roll = np.array([1000, 2000, 3000, 4000], dtype=np.uint64)
    res = evaluate_timebase_qc(idx_roll, ts_roll, session_id="S")
    assert res["is_valid"] is True and res["contiguous"] is True

    # Timestamp uint64 đi lùi: phép trừ uint64 sẽ wrap nếu không ép sang int Python
    ts_back = np.array([5000, 4000, 3000, 2000], dtype=np.uint64)
    res_back = evaluate_timebase_qc(np.arange(4, dtype=np.uint32), ts_back, session_id="S")
    assert res_back["is_valid"] is False
    assert any(QC_BACKWARD_TIME in e for e in res_back["events"])


@pytest.mark.parametrize(
    "field,invalid_values,error_token",
    [
        ("sample_indices", [-2, -1], "INVALID_SAMPLE_INDEX"),
        ("sample_indices", [UINT32_MODULO, UINT32_MODULO + 1], "INVALID_SAMPLE_INDEX"),
        ("sample_indices", [1.0, 2.0], "INVALID_SAMPLE_INDEX"),
        ("sample_indices", [True, 2], "INVALID_SAMPLE_INDEX"),
        ("timestamps_us", [-2, -1], "INVALID_TIMESTAMP"),
        ("timestamps_us", [2**64, 2**64 + 1], "INVALID_TIMESTAMP"),
        ("timestamps_us", [1000.0, 2000.0], "INVALID_TIMESTAMP"),
        ("timestamps_us", [True, 2000], "INVALID_TIMESTAMP"),
    ],
)
def test_timebase_rejects_values_outside_unsigned_integer_domains(field, invalid_values, error_token):
    indices = [1, 2]
    timestamps = [1000, 2000]
    if field == "sample_indices":
        indices = invalid_values
    else:
        timestamps = invalid_values

    result = evaluate_timebase_qc(indices, timestamps, session_id="S")

    assert result["is_valid"] is False
    assert result["status"] == QC_FAILED_TIMEBASE
    assert any(error_token in event for event in result["events"])


@pytest.mark.parametrize(
    "indices,timestamps,error_token",
    [
        ([-1], [1000], "INVALID_SAMPLE_INDEX"),
        ([1], [-1], "INVALID_TIMESTAMP"),
    ],
)
def test_timebase_validates_unsigned_domains_before_single_sample_shortcut(indices, timestamps, error_token):
    result = evaluate_timebase_qc(indices, timestamps, session_id="S")

    assert result["is_valid"] is False
    assert result["status"] == QC_FAILED_TIMEBASE
    assert any(error_token in event for event in result["events"])


def test_timebase_accepts_uint_upper_bounds_and_uint32_rollover():
    max_uint32 = UINT32_MODULO - 1
    max_uint64 = 2**64 - 1

    result = evaluate_timebase_qc(
        [max_uint32 - 1, max_uint32, 0, 1],
        [max_uint64 - 3, max_uint64 - 2, max_uint64 - 1, max_uint64],
        session_id="S",
    )

    assert result["is_valid"] is True
    assert result["status"] == QC_VALID
    assert result["contiguous"] is True


def test_empty_timebase_window_is_rejected_by_both_qc_apis():
    result = evaluate_timebase_qc([], [], session_id="S")

    assert result["status"] == QC_FAILED_TIMEBASE
    assert result["is_valid"] is False
    assert result["coverage"] == 0.0
    assert result["contiguous"] is False

    is_valid, events, missing_samples = check_timebase_qc([], [], session_id="S")
    assert is_valid is False
    assert any("EMPTY_TIMEBASE_WINDOW" in event for event in events)
    assert missing_samples == 0


@pytest.mark.parametrize(
    "indices,timestamps",
    [
        (1, [1]),
        ({"0": 0}, [1]),
        ("12", [1, 2]),
        ([[0], [1]], [1, 2]),
        ([0, 1], np.array([[1, 2]], dtype=np.uint64)),
    ],
)
def test_timebase_rejects_malformed_containers_without_raising(indices, timestamps):
    result = evaluate_timebase_qc(indices, timestamps, session_id="S")
    assert result["is_valid"] is False
    assert result["status"] == QC_FAILED_TIMEBASE


@pytest.mark.parametrize("session_id", ["", "   ", [""], [True]])
def test_single_sample_requires_valid_session_metadata(session_id):
    result = evaluate_timebase_qc([0], [0], session_id=session_id)
    assert result["is_valid"] is False
    assert result["status"] == QC_FAILED_MISSING_METADATA


@pytest.mark.parametrize(
    "signal",
    [5.0, {"x": 1}, "123", [[1.0, 2.0]] * 64, [True] * 64, [True, 1.0] * 32],
)
def test_signal_qc_rejects_malformed_containers_without_raising(signal):
    is_valid, status, cleaned = check_signal_qc(signal)
    assert is_valid is False
    assert cleaned is None
    assert "INVALID_SIGNAL" in status


def test_qc_rejects_invalid_configuration_types():
    with pytest.raises(ValueError):
        evaluate_timebase_qc([0, 1], [1, 2], session_id="S", min_coverage=True)
    with pytest.raises(ValueError):
        evaluate_timebase_qc([0, 1], [1, 2], session_id="S", rollover_modulo=True)
    with pytest.raises(ValueError):
        check_signal_qc(np.arange(64), clipping_limit=np.array([1.0, 2.0]))


def test_signal_qc_uses_finite_statistics_for_extreme_finite_values():
    signal = np.tile([1e308, -1e308], 32)
    is_valid, status, cleaned = check_signal_qc(signal)
    assert is_valid is True
    assert status == QC_VALID
    assert np.all(np.isfinite(cleaned))


def test_single_sample_timebase_remains_valid():
    result = evaluate_timebase_qc([0], [0], session_id="S")

    assert result["status"] == QC_VALID
    assert result["is_valid"] is True
    assert result["coverage"] == 1.0
    assert result["contiguous"] is True


def _clean_frame(n=128, seed=0):
    rng = np.random.default_rng(seed)
    return {
        "recording_id": "REC_T",
        "session_id": "SESS_T",
        "sample_indices": list(range(n)),
        "timestamps_us": [i * 1000 for i in range(n)],
        "acc_x": rng.normal(0, 1, n).tolist(),
        "acc_y": rng.normal(0, 1, n).tolist(),
        "acc_z": rng.normal(0, 1, n).tolist(),
        "current": rng.normal(0, 1, n).tolist(),
        "fs": 1000.0,
    }


def test_parser_clean_window_is_valid():
    out = TelemetryParser().parse_acquisition_frame(_clean_frame())
    assert out["is_valid"] is True
    assert out["overall_status"] == QC_VALID
    assert out["contiguous"] is True and out["coverage"] == 1.0


def test_parser_gap_window_is_never_reported_valid():
    """Window mất mẫu không được trả overall_status=VALID (lỗi nghiêm trọng trong review)."""
    frame = _clean_frame()
    # Bỏ 3 sample_index giữa chừng nhưng giữ nguyên độ dài mảng (mô phỏng mất mẫu)
    frame["sample_indices"] = list(range(0, 50)) + list(range(53, 131))
    frame["timestamps_us"] = [i * 1000 for i in frame["sample_indices"]]
    parser = TelemetryParser()

    out = parser.parse_acquisition_frame(frame)
    assert out["is_valid"] is False
    assert out["overall_status"] == QC_FAILED_GAP
    assert out["overall_status"] != QC_VALID
    assert out["missing_samples_count"] == 3

    out_policy = parser.parse_acquisition_frame(frame, min_coverage=0.9)
    assert out_policy["is_valid"] is True
    assert out_policy["overall_status"] == QC_WARNING_GAP  # hợp lệ có cảnh báo, không phải VALID
    assert out_policy["contiguous"] is False


def test_parser_duplicate_timestamp_and_session_change_are_invalid():
    parser = TelemetryParser()

    dup = _clean_frame()
    dup["timestamps_us"][20] = dup["timestamps_us"][19]
    out_dup = parser.parse_acquisition_frame(dup)
    assert out_dup["is_valid"] is False
    assert out_dup["overall_status"] == QC_FAILED_TIMEBASE

    sess = _clean_frame()
    sess["session_id"] = ["A"] * 64 + ["B"] * 64
    out_sess = parser.parse_acquisition_frame(sess)
    assert out_sess["is_valid"] is False
    assert out_sess["session_changed"] is True
    assert out_sess["overall_status"] == QC_FAILED_TIMEBASE


def test_parser_legacy_timestamps_ms_are_rounded_not_truncated():
    """Làm tròn giữ hai timestamp gần nhau riêng biệt: 1.0004 ms -> 1000 µs, 1.0006 ms -> 1001 µs."""
    frame = _clean_frame()
    del frame["timestamps_us"]
    frame["timestamps_ms"] = [1.0004, 1.0006] + [i + 0.0006 for i in range(2, 128)]
    out = TelemetryParser().parse_acquisition_frame(frame)
    assert out["is_valid"] is True  # không sinh timestamp trùng/lùi do cắt cụt
    assert out["timebase_status"] == QC_VALID
    assert out["coverage"] == 1.0 and out["contiguous"] is True


@pytest.mark.parametrize(
    "invalid_timestamp",
    [np.nan, np.inf, "invalid", -1, 2**64, None, 10**1000],
    ids=["nan", "infinity", "invalid-string", "negative", "uint64-overflow", "type-error", "float-overflow"],
)
def test_parser_rejects_invalid_legacy_timestamps_without_raising(invalid_timestamp):
    frame = _clean_frame()
    del frame["timestamps_us"]
    timestamps_ms = [index * 1.001 for index in range(128)]
    timestamps_ms[10] = invalid_timestamp
    frame["timestamps_ms"] = timestamps_ms

    result = TelemetryParser().parse_acquisition_frame(frame)

    assert result["is_valid"] is False
    assert result["overall_status"] == QC_FAILED_TIMEBASE
    assert "timestamps_ms" in result["error"]


def test_parser_rejects_bool_and_numeric_string_legacy_timestamps():
    for invalid in (True, "1.25"):
        frame = _clean_frame()
        del frame["timestamps_us"]
        frame["timestamps_ms"] = [index + 0.1 for index in range(128)]
        frame["timestamps_ms"][5] = invalid
        result = TelemetryParser().parse_acquisition_frame(frame)
        assert result["is_valid"] is False
        assert result["overall_status"] == QC_FAILED_TIMEBASE


def test_parser_rejects_empty_timebase_window_with_qc_details():
    result = TelemetryParser().parse_acquisition_frame(_clean_frame(n=0))

    assert result["is_valid"] is False
    assert result["overall_status"] == QC_FAILED_TIMEBASE
    assert result["timebase_status"] == QC_FAILED_TIMEBASE
    assert result["coverage"] == 0.0
    assert result["contiguous"] is False


def test_parser_rejects_missing_metadata():
    """Kiểm tra parser từ chối khi thiếu recording_id hoặc session_id (không tự bịa)."""
    parser = TelemetryParser()
    raw = {
        # Thiếu recording_id và session_id
        "sample_indices": [1, 2],
        "timestamps_us": [1000, 2000],
    }
    result = parser.parse_acquisition_frame(raw)
    assert result["is_valid"] is False
    assert result["overall_status"] == QC_FAILED_MISSING_METADATA


@pytest.mark.parametrize(
    "field,value,expected_status",
    [
        ("recording_id", "   ", QC_FAILED_MISSING_METADATA),
        ("session_id", " ", QC_FAILED_MISSING_METADATA),
        ("session_id", True, QC_FAILED_MISSING_METADATA),
        ("session_id", ["S"] * 127, QC_FAILED_LENGTH_MISMATCH),
    ],
)
def test_parser_rejects_invalid_metadata_before_signal_processing(field, value, expected_status):
    frame = _clean_frame()
    frame[field] = value
    result = TelemetryParser().parse_acquisition_frame(frame)
    assert result["is_valid"] is False
    assert result["overall_status"] == expected_status


@pytest.mark.parametrize(
    "field,value",
    [
        ("sample_indices", 5),
        ("sample_indices", {"0": 0}),
        ("sample_indices", "0123"),
        ("timestamps_us", np.zeros((128, 1), dtype=np.uint64)),
        ("acc_x", 3.0),
        ("acc_y", {"samples": []}),
        ("acc_z", [[0.0] * 128]),
    ],
)
def test_parser_rejects_malformed_containers_without_raising(field, value):
    frame = _clean_frame()
    frame[field] = value
    result = TelemetryParser().parse_acquisition_frame(frame)
    assert result["is_valid"] is False
    assert result["overall_status"] != QC_VALID


def test_parser_rejects_mixed_bool_numeric_channel_before_numpy_coercion():
    frame = _clean_frame()
    frame["acc_x"] = [True, 1.0] * 64

    result = TelemetryParser().parse_acquisition_frame(frame)

    assert result["is_valid"] is False
    assert result["overall_status"] == "QC_FAILED"
    assert "acc_x" in result["error"]


def test_thermal_f44_requires_more_than_one_sample():
    """Kiểm tra F44 bắt buộc > 1 mẫu mới tính độ lệch chuẩn (không trả 0 VALID)."""
    t_single = [42.0]
    res = compute_motor_thermal_features(t_single)
    assert res["F44"] is None
    assert "NOT_COMPUTABLE" in res["F44_STATUS"]


def test_leakage_safe_split_raises_value_error():
    """Kiểm tra hàm chia dữ liệu an toàn và ném lỗi ValueError nếu có trùng lặp."""
    manifest = []
    for rec_idx in range(20):
        rec_id = f"REC_{rec_idx:03d}"
        for win_idx in range(5):
            manifest.append({
                "recording_id": rec_id,
                "window_id": f"{rec_id}_W_{win_idx}",
            })

    train_m, val_m, test_m = leakage_safe_split(manifest, train_ratio=0.7, val_ratio=0.15, test_ratio=0.15)
    train_recs = set(x["recording_id"] for x in train_m)
    val_recs = set(x["recording_id"] for x in val_m)
    test_recs = set(x["recording_id"] for x in test_m)

    assert len(train_recs.intersection(val_recs)) == 0
    assert len(train_recs.intersection(test_recs)) == 0
    assert len(val_recs.intersection(test_recs)) == 0

def test_split_keeps_transitively_linked_provenance_together():
    manifest = [
        dict(recording_id="a", motor_id="m1", setup_id="s1", session_id="x"),
        dict(recording_id="b", motor_id="m1", setup_id="s2", session_id="y"),
        dict(recording_id="c", motor_id="m2", setup_id="s2", session_id="z"),
        dict(recording_id="d", motor_id="m3", setup_id="s3", session_id="z"),
        dict(recording_id="e", motor_id="m4", setup_id="s4", session_id="v"),
        dict(recording_id="f", motor_id="m5", setup_id="s5", session_id="w"),
    ]
    options = dict(group_by=("motor_id", "setup_id", "session_id"),
                   train_ratio=1/3, val_ratio=1/3, test_ratio=1/3)
    def memberships(rows):
        return [set(row["recording_id"] for row in split)
                for split in leakage_safe_split(rows, **options)]
    groups = memberships(manifest)
    assert len([group for group in groups if group]) == 3
    assert {"a", "b", "c", "d"} in groups
    assert groups == memberships(reversed(manifest))


def test_split_rejects_absent_selected_metadata_and_invalid_ratios():
    with pytest.raises(ValueError, match="session_id"):
        leakage_safe_split([{"recording_id": "a", "session_id": None}], group_by="session_id")
    with pytest.raises(ValueError, match="ratios"):
        leakage_safe_split([{"recording_id": "a"}], test_ratio=0)
