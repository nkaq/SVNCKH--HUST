"""
Module: ml/features/current.py
Mục đích: Tính toán 10 đặc trưng dòng điện (F25 - F34) từ cảm biến ACS724 theo PROPOSED CONTRACT V0.2.
Đặc tả:
  - F25: Mean Current (DC component)
  - F26: Total RMS Current
  - F27: Ripple RMS Current (AC Component)
  - F28: Absolute Peak Current
  - F29: Current Peak-to-Peak
  - F30: Current Crest Factor (Absolute Peak / Total RMS)
  - F31: Ripple Skewness
  - F32: Ripple Kurtosis
  - F33: Dominant Ripple Frequency
  - F34: Ripple 1X Rotational Amplitude (cần RPM và harmonic_tol_hz)
"""

import numpy as np
from scipy.signal import periodogram

from .vibration_spectral import _one_sided_amplitude, _resolve_band


def _finite_positive_float(value):
    if isinstance(value, (bool, np.bool_)):
        return None
    try:
        numeric_value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if np.isfinite(numeric_value) and numeric_value > 0:
        return numeric_value
    return None


def _check_valid_current(current, min_len=64):
    if current is None:
        return False, "NOT_COMPUTABLE (Dữ liệu dòng điện rỗng/None)"
    try:
        arr = np.asarray(current, dtype=float)
    except Exception:
        return False, "NOT_COMPUTABLE (Không thể chuyển sang số thực)"

    if arr.ndim != 1:
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_SHAPE)"
    if len(arr) < min_len:
        return False, f"NOT_COMPUTABLE (Số mẫu {len(arr)} < {min_len})"
    if np.any(np.isnan(arr)):
        return False, "NOT_COMPUTABLE (Dòng điện chứa NaN)"
    if np.any(np.isinf(arr)):
        return False, "NOT_COMPUTABLE (Dòng điện chứa Inf)"

    return True, arr


def extract_current_features(current, fs=None, rpm=None, harmonic_tol_hz=None, current_search_band_hz=None):
    """Trích xuất F25 đến F34 từ cảm biến ACS724."""
    res = {}
    ok, data = _check_valid_current(current)
    if not ok:
        for i in range(25, 35):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = data
        return res

    fs_value = _finite_positive_float(fs)
    rpm_value = _finite_positive_float(rpm)
    harmonic_tol_value = _finite_positive_float(harmonic_tol_hz)

    mean_i = float(np.mean(data))
    total_rms = float(np.sqrt(np.mean(data**2)))
    ripple = data - mean_i
    sigma_rip = float(np.std(ripple))
    peak_abs = float(np.max(np.abs(data)))
    p2p = float(np.max(data) - np.min(data))

    # F25: Mean Current
    res["F25"] = mean_i
    res["F25_STATUS"] = "VALID"

    # F26: Total RMS Current
    res["F26"] = total_rms
    res["F26_STATUS"] = "VALID"

    # F27: Ripple RMS Current
    res["F27"] = float(np.sqrt(np.mean(ripple**2)))
    res["F27_STATUS"] = "VALID"

    # F28: Absolute Peak Current
    res["F28"] = peak_abs
    res["F28_STATUS"] = "VALID"

    # F29: Current Peak-to-Peak
    res["F29"] = p2p
    res["F29_STATUS"] = "VALID"

    # F30: Current Crest Factor (Absolute Peak / Total RMS)
    if total_rms > 1e-4:
        res["F30"] = float(peak_abs / total_rms)
        res["F30_STATUS"] = "VALID"
    else:
        res["F30"] = None
        res["F30_STATUS"] = "NOT_COMPUTABLE (Total RMS quá nhỏ <= 1e-4)"

    # F31: Ripple Skewness
    if sigma_rip > 1e-4:
        res["F31"] = float(np.mean(ripple**3) / (sigma_rip**3))
        res["F31_STATUS"] = "VALID"
    else:
        res["F31"] = None
        res["F31_STATUS"] = "NOT_COMPUTABLE (Độ gợn dòng quá nhỏ <= 1e-4)"

    # F32: Ripple Kurtosis
    if sigma_rip > 1e-4:
        res["F32"] = float(np.mean(ripple**4) / (sigma_rip**4))
        res["F32_STATUS"] = "VALID"
    else:
        res["F32"] = None
        res["F32_STATUS"] = "NOT_COMPUTABLE (Độ gợn dòng quá nhỏ <= 1e-4)"

    # F33: maximize the one-sided AC current PSD in the configured band.
    res["F33"] = None
    if fs_value is None or len(data) < 128:
        res["F33_STATUS"] = "NOT_COMPUTABLE (INVALID_FS_OR_INSUFFICIENT_SAMPLES)"
    elif current_search_band_hz is None:
        res["F33_STATUS"] = "NOT_COMPUTABLE (MISSING_CURRENT_SEARCH_BAND)"
    else:
        lo, hi, _, error = _resolve_band(current_search_band_hz, fs_value / 2)
        if error is None:
            freqs, psd = periodogram(
                ripple, fs=fs_value, window=np.hanning(len(ripple)), detrend=False, scaling="density"
            )
            in_band = (freqs > 0) & (freqs >= lo) & (freqs <= hi)
            band_psd = psd[in_band]
            if band_psd.size:
                if np.all(np.isfinite(band_psd)) and np.any(band_psd > 0):
                    res["F33"] = float(freqs[in_band][np.argmax(band_psd)])
                    res["F33_STATUS"] = "VALID"
                else:
                    error = "NOT_COMPUTABLE (INVALID_OR_ZERO_RIPPLE_SPECTRUM)"
            else:
                error = "NOT_COMPUTABLE (UNRESOLVED_CURRENT_SEARCH_BAND)"
        if error is not None:
            res["F33_STATUS"] = error

    # F34: Ripple 1X Rotational Amplitude (cần RPM, fs và harmonic_tol_hz)
    if rpm_value is None or fs_value is None or len(data) < 128:
        res["F34"] = None
        res["F34_STATUS"] = "NOT_COMPUTABLE (RPM và fs phải hữu hạn, dương; cần tối thiểu 128 mẫu)"
    elif harmonic_tol_value is None:
        res["F34"] = None
        res["F34_STATUS"] = "NOT_COMPUTABLE (harmonic_tol_hz phải hữu hạn và dương)"
    else:
        f1x = rpm_value / 60.0
        nyquist = fs_value / 2.0
        if f1x > nyquist:
            res["F34"] = None
            res["F34_STATUS"] = (
                f"NOT_COMPUTABLE (1X_TARGET_ABOVE_NYQUIST: {f1x:g} Hz > {nyquist:g} Hz)"
            )
            return res

        N = len(ripple)
        w = np.hanning(N)
        sum_w = np.sum(w)
        fft_rip = _one_sided_amplitude(np.fft.rfft(ripple * w), sum_w, N)
        freqs = np.fft.rfftfreq(N, d=1.0 / fs_value)
        delta = harmonic_tol_value
        mask_1x = (freqs > 0) & (freqs >= f1x - delta) & (freqs <= f1x + delta)
        if np.any(mask_1x):
            res["F34"] = float(np.max(fft_rip[mask_1x]))
            res["F34_STATUS"] = "VALID"
        else:
            res["F34"] = None
            res["F34_STATUS"] = f"NOT_COMPUTABLE (Không có bin trong dải 1X {f1x:.1f}Hz)"

    return res
