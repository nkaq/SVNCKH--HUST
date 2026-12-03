"""
Module: ml/features/fusion.py
Mục đích: Tính toán 2 đặc trưng kết hợp đa kênh (F49, F50) theo PROPOSED CONTRACT V0.2.
Đặc tả:
  - F49: Causal Thermal Delta = Median({T_motor(ti) - T_ambient_causal(ti)}) với TTL được phê duyệt.
  - F50: Vibration-Current Magnitude-Squared Coherence tại 1X với kiểm tra cùng sampling grid
         (fs_vib == fs_cur), đồng bộ timebase (ghép cặp theo chỉ số - assumption ghi rõ ở hàm) và đủ Welch segments.
"""

import numpy as np
from scipy import signal as sp_signal

from ._numeric import centered_normalized, finite_scalar, finite_vector


def _finite_vector(values):
    return finite_vector(values)


def _positive_finite(value):
    numeric = finite_scalar(value)
    return numeric is not None and numeric > 0


def _validate_ambient_history(history):
    if history is None:
        return []
    if isinstance(history, (str, bytes, dict)):
        return None
    try:
        iterator = iter(history)
    except TypeError:
        return None
    samples = []
    for event in iterator:
        if not isinstance(event, dict):
            return None
        timestamp = finite_scalar(event.get("t"))
        value = finite_scalar(event.get("val"))
        if timestamp is None or value is None or not -40.0 <= value <= 80.0:
            return None
        samples.append((timestamp, value))
    previous = -np.inf
    for timestamp, value in samples:
        if timestamp <= previous:
            return None
        previous = timestamp
    return samples


def _query_ambient(samples, timestamp, ttl_sec):
    if not samples:
        return None, "NO_DATA"
    for event_time, value in reversed(samples):
        if event_time <= timestamp:
            if timestamp - event_time > ttl_sec:
                return None, "STALE_DATA"
            return value, "VALID"
    return None, "NO_PRIOR_DATA"


def query_causal_ambient_sample(ambient_history, t_query_sec, ttl_sec):
    """Find the closest causal ambient reading within TTL."""
    samples = _validate_ambient_history(ambient_history)
    if samples is None:
        return None, "INVALID_AMBIENT_HISTORY"
    query = _finite_vector([t_query_sec])
    if query is None or not _positive_finite(ttl_sec):
        return None, "INVALID_QUERY"
    return _query_ambient(samples, query[0], ttl_sec)


def compute_f49_median_causal_thermal_delta(temp_motor_samples, temp_motor_timestamps, ambient_history, ttl_sec=None):
    """Return the median delta over causal pairs within the configured TTL."""
    if not _positive_finite(ttl_sec):
        return None, "NOT_COMPUTABLE (INVALID_TTL)"

    motor = _finite_vector(temp_motor_samples)
    timestamps = _finite_vector(temp_motor_timestamps)
    if motor is None:
        return None, "NOT_COMPUTABLE (INVALID_MOTOR_TEMPERATURE)"
    if np.any(motor < -20.0) or np.any(motor > 180.0):
        return None, "NOT_COMPUTABLE (INVALID_MOTOR_TEMPERATURE)"
    if timestamps is None or np.any(timestamps[1:] <= timestamps[:-1]):
        return None, "NOT_COMPUTABLE (INVALID_TIMEBASE: motor)"
    if not motor.size or motor.size != timestamps.size:
        return None, "NOT_COMPUTABLE (LENGTH_MISMATCH: motor temperature and timestamps)"

    ambient = _validate_ambient_history(ambient_history)
    if ambient is None:
        return None, "NOT_COMPUTABLE (INVALID_AMBIENT_HISTORY)"

    deltas = []
    with np.errstate(over="ignore", invalid="ignore"):
        for value, timestamp in zip(motor, timestamps):
            ambient_value, status = _query_ambient(ambient, timestamp, ttl_sec)
            if status == "VALID":
                deltas.append(value - ambient_value)
        if not deltas:
            return None, "NOT_COMPUTABLE (NO_CAUSAL_PAIRS_WITHIN_TTL)"
        median_delta = float(np.median(deltas))
    if not np.isfinite(median_delta) or not np.all(np.isfinite(deltas)):
        return None, "NOT_COMPUTABLE (NONFINITE_DELTA)"
    return median_delta, "VALID"


def compute_f50_synchronized_coherence_1x(vib_signal, vib_timestamps_sec,
                                          cur_signal, cur_timestamps_sec,
                                          fs_vib, fs_cur, rpm,
                                          sync_tolerance_us=None,
                                          harmonic_tol_hz=None):
    """Compute Welch coherence on equal-length, index-aligned sampling grids."""
    for name, value in (
        ("rpm", rpm), ("fs_vib", fs_vib), ("fs_cur", fs_cur),
        ("sync_tolerance_us", sync_tolerance_us), ("harmonic_tol_hz", harmonic_tol_hz),
    ):
        if not _positive_finite(value):
            return None, f"NOT_COMPUTABLE (INVALID_CONFIG: {name})"

    if not np.isclose(fs_vib, fs_cur, rtol=1e-9, atol=0.0):
        return None, "NOT_COMPUTABLE (SAMPLING_RATE_MISMATCH)"
    fs = fs_vib

    x, y = _finite_vector(vib_signal), _finite_vector(cur_signal)
    t_vib, t_cur = _finite_vector(vib_timestamps_sec), _finite_vector(cur_timestamps_sec)
    if x is None or y is None:
        return None, "NOT_COMPUTABLE (INVALID_SIGNAL)"
    if t_vib is None or t_cur is None:
        return None, "NOT_COMPUTABLE (INVALID_TIMEBASE)"
    N = x.size
    if not N == y.size == t_vib.size == t_cur.size:
        return None, "NOT_COMPUTABLE (LENGTH_MISMATCH)"
    if N < 256:
        return None, "NOT_COMPUTABLE (INSUFFICIENT_SAMPLES: Welch requires 256)"

    fs_vib = float(fs_vib)
    fs_cur = float(fs_cur)
    sync_tolerance_sec = float(sync_tolerance_us) * 1e-6
    harmonic_tol_hz = float(harmonic_tol_hz)
    # Stay below half a sample even when cross-channel sync tolerance is larger.
    for timestamps, rate in ((t_vib, fs_vib), (t_cur, fs_cur)):
        period = 1.0 / float(rate)
        if not np.isfinite(period) or period <= 0:
            return None, "NOT_COMPUTABLE (INVALID_CONFIG: sampling period)"
        grid_tolerance = min(sync_tolerance_sec, period / 4)
        with np.errstate(over="ignore", invalid="ignore"):
            relative_time = timestamps - timestamps[0]
            grid_error = relative_time - np.arange(N) * period
            interval_error = np.diff(timestamps) - period
        if (
            np.any(timestamps[1:] <= timestamps[:-1])
            or not np.all(np.isfinite(grid_error))
            or np.any(np.abs(grid_error) > grid_tolerance)
            or np.any(np.abs(interval_error) > grid_tolerance)
        ):
            return None, "NOT_COMPUTABLE (INVALID_TIMEBASE: sampling grid)"

    with np.errstate(over="ignore"):
        offset = np.max(np.abs(t_vib - t_cur))
    if offset > sync_tolerance_sec:
        return None, "NOT_COMPUTABLE (SYNC_FAILED)"

    # 2. Kiểm tra Welch Segments
    centered_signals = []
    for values in (x, y):
        centered, scale, _ = centered_normalized(values)
        std_normalized = float(np.std(centered))
        if (
            not np.isfinite(std_normalized)
            or std_normalized <= 0
            or scale <= 1e-6 / std_normalized
        ):
            return None, "NOT_COMPUTABLE (INVALID_SIGNAL_VARIANCE)"
        centered_signals.append(centered)
    x, y = centered_signals

    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        return None, "NOT_COMPUTABLE (INVALID_SIGNAL_VARIANCE)"

    # Đảm bảo nperseg nhỏ hơn N để có ít nhất 3 segments với overlap 50%
    nperseg = min(128, N // 2)
    step = nperseg // 2
    n_segments = (N - nperseg) // step + 1
    if n_segments < 3:
        return None, f"NOT_COMPUTABLE (Số segments Welch {n_segments} < 3, không đủ tin cậy thống kê)"

    try:
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            freqs, cxy = sp_signal.coherence(
                x, y, fs=fs, window="hann", nperseg=nperseg, noverlap=step
            )
    except (ValueError, FloatingPointError, OverflowError):
        return None, "NOT_COMPUTABLE (WELCH_NUMERICAL_FAILURE)"
    if not np.all(np.isfinite(freqs)):
        return None, "NOT_COMPUTABLE (INVALID_FREQUENCY_GRID)"

    # 3. Đánh giá tại tần số 1X
    f1x = float(rpm) / 60.0
    delta = harmonic_tol_hz
    if not 0 < f1x <= fs / 2:
        return None, "NOT_COMPUTABLE (1X_OUTSIDE_NYQUIST)"
    mask = (freqs > 0) & (freqs >= f1x - delta) & (freqs <= f1x + delta)
    if not np.any(mask):
        return None, f"NOT_COMPUTABLE (Không có bin phổ quanh tần số 1X={f1x:.1f}Hz)"

    if not np.all(np.isfinite(cxy[mask])):
        return None, "NOT_COMPUTABLE (NONFINITE_COHERENCE)"
    coh_1x = float(np.max(cxy[mask]))
    return float(np.clip(coh_1x, 0.0, 1.0)), "VALID"


def extract_fusion_features(temp_motor_samples, temp_motor_timestamps,
                            ambient_history,
                            vib_sig, vib_timestamps,
                            cur_sig, cur_timestamps,
                            fs_vib, fs_cur, rpm,
                            ttl_sec=None, sync_tolerance_us=None, harmonic_tol_hz=None):
    """Trích xuất F49 và F50."""
    res = {}
    res["F49"], res["F49_STATUS"] = compute_f49_median_causal_thermal_delta(
        temp_motor_samples, temp_motor_timestamps, ambient_history, ttl_sec=ttl_sec
    )
    res["F50"], res["F50_STATUS"] = compute_f50_synchronized_coherence_1x(
        vib_sig, vib_timestamps, cur_sig, cur_timestamps, fs_vib, fs_cur, rpm,
        sync_tolerance_us=sync_tolerance_us, harmonic_tol_hz=harmonic_tol_hz
    )
    return res
