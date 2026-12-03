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

from ._numeric import centered_normalized, finite_scalar, finite_vector, rescale_finite
from .vibration_spectral import _one_sided_amplitude, _resolve_band


def _finite_positive_float(value):
    numeric_value = finite_scalar(value)
    return numeric_value if numeric_value is not None and numeric_value > 0 else None


def _check_valid_current(current, min_len=64):
    if current is None:
        return False, "NOT_COMPUTABLE (Dữ liệu dòng điện rỗng/None)"
    if isinstance(current, (str, bytes, dict)):
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_TYPE)"
    arr = finite_vector(current)
    if arr is not None:
        if len(arr) < min_len:
            return False, f"NOT_COMPUTABLE (Số mẫu {len(arr)} < {min_len})"
        return True, arr
    try:
        raw = np.asarray(current)
    except (TypeError, ValueError, OverflowError):
        return False, "NOT_COMPUTABLE (Không thể chuyển sang số thực)"
    if raw.ndim != 1:
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_SHAPE)"
    if raw.dtype.kind in "bSUV":
        return False, "NOT_COMPUTABLE (INVALID_SIGNAL_TYPE)"
    try:
        numeric = np.asarray(raw, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return False, "NOT_COMPUTABLE (Không thể chuyển sang số thực)"
    if np.any(np.isnan(numeric)):
        return False, "NOT_COMPUTABLE (Dòng điện chứa NaN)"
    if np.any(np.isinf(numeric)):
        return False, "NOT_COMPUTABLE (Dòng điện chứa Inf)"
    return False, "NOT_COMPUTABLE (INVALID_SIGNAL_TYPE)"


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

    ripple_normalized, ripple_scale, _ = centered_normalized(data)
    data_scale = float(np.max(np.abs(data)))
    normalized = data / data_scale if data_scale else np.zeros_like(data)
    with np.errstate(over="ignore", invalid="ignore"):
        offsets = data - data[0]
    if np.all(np.isfinite(offsets)):
        mean_i = float(data[0] + np.mean(offsets))
    else:
        mean_i = rescale_finite(float(np.mean(normalized)), data_scale)
    if mean_i is not None and not np.isfinite(mean_i):
        mean_i = None
    ripple_std_normalized = float(np.sqrt(np.mean(ripple_normalized**2)))
    total_rms = rescale_finite(float(np.sqrt(np.mean(normalized**2))), data_scale)
    sigma_rip = rescale_finite(ripple_std_normalized, ripple_scale)
    peak_abs = rescale_finite(float(np.max(np.abs(normalized))), data_scale)
    p2p = rescale_finite(
        float(np.max(ripple_normalized) - np.min(ripple_normalized)), ripple_scale
    )

    # F25: Mean Current
    res["F25"] = mean_i
    res["F25_STATUS"] = "VALID" if mean_i is not None else "NOT_COMPUTABLE (Mean current không hữu hạn)"

    # F26: Total RMS Current
    res["F26"] = total_rms
    res["F26_STATUS"] = "VALID" if total_rms is not None else "NOT_COMPUTABLE (Total RMS không hữu hạn)"

    # F27: Ripple RMS Current
    res["F27"] = sigma_rip
    res["F27_STATUS"] = "VALID" if sigma_rip is not None else "NOT_COMPUTABLE (Ripple RMS không hữu hạn)"

    # F28: Absolute Peak Current
    res["F28"] = peak_abs
    res["F28_STATUS"] = "VALID" if peak_abs is not None else "NOT_COMPUTABLE (Peak current không hữu hạn)"

    # F29: Current Peak-to-Peak
    res["F29"] = p2p
    res["F29_STATUS"] = "VALID" if p2p is not None else "NOT_COMPUTABLE (Peak-to-peak không hữu hạn)"

    # F30: Current Crest Factor (Absolute Peak / Total RMS)
    if total_rms is None or peak_abs is None:
        res["F30"] = None
        res["F30_STATUS"] = "NOT_COMPUTABLE (Peak hoặc RMS không hữu hạn)"
    elif total_rms > 1e-4:
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
            crest = float(peak_abs / total_rms)
        if np.isfinite(crest):
            res["F30"] = crest
            res["F30_STATUS"] = "VALID"
        else:
            res["F30"] = None
            res["F30_STATUS"] = "NOT_COMPUTABLE (Crest factor không hữu hạn)"
    else:
        res["F30"] = None
        res["F30_STATUS"] = "NOT_COMPUTABLE (Total RMS quá nhỏ <= 1e-4)"

    # F31: Ripple Skewness
    if sigma_rip is None:
        res["F31"] = None
        res["F31_STATUS"] = "NOT_COMPUTABLE (Ripple std không hữu hạn)"
    elif sigma_rip > 1e-4 and ripple_std_normalized > 0:
        standardized_ripple = ripple_normalized / ripple_std_normalized
        with np.errstate(over="ignore", invalid="ignore"):
            skewness = float(np.mean(standardized_ripple**3))
        if np.isfinite(skewness):
            res["F31"] = skewness
            res["F31_STATUS"] = "VALID"
        else:
            res["F31"] = None
            res["F31_STATUS"] = "NOT_COMPUTABLE (Skewness không hữu hạn)"
    else:
        res["F31"] = None
        res["F31_STATUS"] = "NOT_COMPUTABLE (Độ gợn dòng quá nhỏ <= 1e-4)"

    # F32: Ripple Kurtosis
    if sigma_rip is None:
        res["F32"] = None
        res["F32_STATUS"] = "NOT_COMPUTABLE (Ripple std không hữu hạn)"
    elif sigma_rip > 1e-4 and ripple_std_normalized > 0:
        standardized_ripple = ripple_normalized / ripple_std_normalized
        with np.errstate(over="ignore", invalid="ignore"):
            kurtosis = float(np.mean(standardized_ripple**4))
        if np.isfinite(kurtosis):
            res["F32"] = kurtosis
            res["F32_STATUS"] = "VALID"
        else:
            res["F32"] = None
            res["F32_STATUS"] = "NOT_COMPUTABLE (Kurtosis không hữu hạn)"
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
            try:
                freqs, psd = periodogram(
                    ripple_normalized, fs=fs_value, window=np.hanning(len(data)),
                    detrend=False, scaling="density"
                )
            except (ValueError, FloatingPointError, OverflowError):
                error = "NOT_COMPUTABLE (INVALID_OR_ZERO_RIPPLE_SPECTRUM)"
            else:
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
        if not np.isfinite(f1x) or f1x > nyquist:
            res["F34"] = None
            res["F34_STATUS"] = (
                f"NOT_COMPUTABLE (1X_TARGET_ABOVE_NYQUIST: {f1x:g} Hz > {nyquist:g} Hz)"
            )
            return res

        N = len(data)
        w = np.hanning(N)
        sum_w = np.sum(w)
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
            period = 1.0 / fs_value
            fft_rip_normalized = _one_sided_amplitude(
                np.fft.rfft(ripple_normalized * w), sum_w, N
            )
            freqs = np.fft.rfftfreq(N, d=period)
        if not (np.isfinite(period) and period > 0 and np.all(np.isfinite(freqs))):
            res["F34"] = None
            res["F34_STATUS"] = "NOT_COMPUTABLE (INVALID_FREQUENCY_GRID)"
        else:
            delta = harmonic_tol_value
            mask_1x = (freqs > 0) & (freqs >= f1x - delta) & (freqs <= f1x + delta)
            if np.any(mask_1x):
                amplitude = rescale_finite(float(np.max(fft_rip_normalized[mask_1x])), ripple_scale)
                if amplitude is not None:
                    res["F34"] = amplitude
                    res["F34_STATUS"] = "VALID"
                else:
                    res["F34"] = None
                    res["F34_STATUS"] = "NOT_COMPUTABLE (Harmonic amplitude không hữu hạn)"
            else:
                res["F34"] = None
                res["F34_STATUS"] = f"NOT_COMPUTABLE (Không có bin trong dải 1X {f1x:.1f}Hz)"

    return res
