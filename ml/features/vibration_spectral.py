"""
Module: ml/features/vibration_spectral.py
Mục đích: Tính toán các đặc trưng rung động miền tần số (F16 - F24) theo PROPOSED CONTRACT V0.2.
Đặc tả:
  - F16: Dominant Vibration Frequency = argmax PSD trong dải tìm kiếm phổ spectral_search_band_hz [f_lo, f_hi]
         (config PENDING; thiếu -> NOT_COMPUTABLE, không tự đoán dải)
  - F17: Dominant Spectral Peak Amplitude tại bin F16 (bù Coherent Gain; không nhân đôi DC/Nyquist chẵn)
  - F18: Spectral Centroid (toàn phổ (0, Nyquist])
  - F19: Normalized Spectral Entropy (toàn phổ (0, Nyquist])
  - F20, F21, F22: Low/Mid/High band Energy = sum(PSD_one_sided * df)  -> đơn vị (m/s^2)^2 (ĐÃ tích phân, không còn /Hz)
  - F23, F24: 1X, 2X Rotational Harmonic Amplitude

Quy ước dải (bands_config, spectral_search_band_hz):
  - Giá trị (f_min, f_max) tính bằng Hz; f_max=None nghĩa là Nyquist (bao gồm bin Nyquist).
  - Dải năng lượng F20-F22 là nửa mở [f_min, f_max) để các dải liền kề không đếm trùng bin;
    nếu f_max >= Nyquist thì bao gồm cả bin Nyquist.
  - Dải tìm kiếm F16/F17 là đóng [f_lo, f_hi]. Bin DC (0 Hz) luôn bị loại.
  - Dải không hợp lệ / vượt Nyquist / không có bin FFT nào -> NOT_COMPUTABLE
    ("không có bin" khác "năng lượng bằng 0": KHÔNG trả 0.0 VALID).
"""

import numpy as np

from ._numeric import centered_normalized, finite_scalar, finite_vector


def _finite_positive_float(value):
    numeric_value = finite_scalar(value)
    return numeric_value if numeric_value is not None and numeric_value > 0 else None


def _resolve_band(band, nyquist):
    """
    Chuẩn hóa dải tần. Trả về (f_lo, f_hi, upper_inclusive, error_status).
    error_status = None nếu dải hợp lệ về mặt cấu hình.
    """
    if band is None:
        return None, None, False, "NOT_COMPUTABLE (INVALID_BAND: dải tần là None)"
    try:
        if isinstance(band, (str, bytes, dict)) or len(band) != 2:
            raise ValueError
        f_lo = finite_scalar(band[0])
        f_hi = finite_scalar(nyquist) if band[1] is None else finite_scalar(band[1])
        if f_lo is None or f_hi is None:
            raise ValueError
    except (TypeError, ValueError, OverflowError, IndexError, KeyError):
        return None, None, False, "NOT_COMPUTABLE (INVALID_BAND: cần cặp (f_min, f_max) dạng số)"

    if f_lo < 0 or f_hi <= f_lo:
        return None, None, False, f"NOT_COMPUTABLE (INVALID_BAND: [{band[0]}, {band[1]}] không thỏa 0 <= f_min < f_max)"

    if f_lo >= nyquist or f_hi > nyquist:
        return None, None, False, (
            f"NOT_COMPUTABLE (BAND_OUTSIDE_NYQUIST_OR_NO_BINS: dải [{f_lo:g}, {f_hi:g}] Hz "
            f"vượt Nyquist {nyquist:g} Hz)"
        )
    return f_lo, f_hi, f_hi >= nyquist, None


def _band_mask(freqs, f_lo, f_hi, upper_inclusive):
    if upper_inclusive:
        return (freqs >= f_lo) & (freqs <= f_hi)
    return (freqs >= f_lo) & (freqs < f_hi)


def _one_sided_amplitude(fft_values, sum_w, n_samples):
    scale = np.full(fft_values.shape, 2.0)
    scale[0] = 1.0
    if n_samples % 2 == 0:
        scale[-1] = 1.0
    return scale * np.abs(fft_values) / sum_w


def compute_spectral_psd(acc_x, acc_y, acc_z, fs):
    """
    Tính One-Sided PSD (tổng 3 trục) và biên độ chuẩn hóa có bù Coherent Gain.
    Không lấy magnitude vector trước FFT.
    Đơn vị PSD: (m/s^2)^2 / Hz. Tích phân sum(PSD) * df có đơn vị (m/s^2)^2.
    """
    fs_value = _finite_positive_float(fs)
    if fs_value is None:
        return None, None, None, "NOT_COMPUTABLE (Thiếu tần số lấy mẫu fs hoặc fs <= 0)"

    axes = []
    for axis_sig in [acc_x, acc_y, acc_z]:
        if axis_sig is None:
            return None, None, None, "NOT_COMPUTABLE (Một trong 3 trục rỗng/None)"
        arr = finite_vector(axis_sig)
        if arr is None:
            if isinstance(axis_sig, (str, bytes, dict)):
                return None, None, None, "NOT_COMPUTABLE (INVALID_VIBRATION_AXIS)"
            try:
                raw = np.asarray(axis_sig)
            except (TypeError, ValueError, OverflowError):
                return None, None, None, "NOT_COMPUTABLE (INVALID_VIBRATION_AXIS)"
            if raw.ndim != 1:
                return None, None, None, "NOT_COMPUTABLE (INVALID_SIGNAL_SHAPE)"
            try:
                numeric = np.asarray(raw, dtype=float)
            except (TypeError, ValueError, OverflowError):
                return None, None, None, "NOT_COMPUTABLE (INVALID_VIBRATION_AXIS)"
            if np.any(np.isnan(numeric)):
                return None, None, None, "NOT_COMPUTABLE (Tín hiệu chứa NaN/Inf)"
            if np.any(np.isinf(numeric)):
                return None, None, None, "NOT_COMPUTABLE (Tín hiệu chứa NaN/Inf)"
            return None, None, None, "NOT_COMPUTABLE (INVALID_VIBRATION_AXIS)"
        axes.append(arr)
    acc_x, acc_y, acc_z = axes

    N = len(acc_x)
    if not N == len(acc_y) == len(acc_z):
        return None, None, None, "NOT_COMPUTABLE (LENGTH_MISMATCH: vibration axes)"
    if N < 128:
        return None, None, None, f"NOT_COMPUTABLE (Số mẫu {N} < 128 không đủ làm FFT)"

    period = 1.0 / fs_value
    nyquist = fs_value / 2.0
    frequency_step = fs_value / N
    if not all(np.isfinite(value) and value > 0 for value in (period, nyquist, frequency_step)):
        return None, None, None, "NOT_COMPUTABLE (INVALID_FS_RANGE)"

    # Cửa sổ Hanning
    w = np.hanning(N)
    sum_w = np.sum(w)
    sum_w_sq = np.sum(w**2)
    if not (np.isfinite(sum_w) and np.isfinite(sum_w_sq) and sum_w > 0 and sum_w_sq > 0):
        return None, None, None, "NOT_COMPUTABLE (INVALID_WINDOW_NORMALIZATION)"

    # Chuẩn hóa từng trục trước FFT để tránh overflow trong trung bình và phép biến đổi.
    amplitudes = []
    psd_axes = []
    with np.errstate(over="ignore", under="ignore", divide="ignore", invalid="ignore"):
        for axis in axes:
            centered, scale, _ = centered_normalized(axis)
            fft_normalized = np.fft.rfft(centered * w)
            amplitude_normalized = _one_sided_amplitude(fft_normalized, sum_w, N)
            amplitude = amplitude_normalized * scale
            psd_normalized = (
                (np.abs(fft_normalized) ** 2 / sum_w_sq) / fs_value
            )
            psd_axis = (psd_normalized * scale) * scale
            if not np.all(np.isfinite(amplitude)) or not np.all(np.isfinite(psd_axis)):
                return None, None, None, "NOT_COMPUTABLE (NONFINITE_SPECTRAL_INTERMEDIATE)"
            amplitudes.append(amplitude)
            psd_axes.append(psd_axis)

        freqs = np.fft.rfftfreq(N, d=period)
    if not np.all(np.isfinite(freqs)):
        return None, None, None, "NOT_COMPUTABLE (INVALID_FREQUENCY_GRID)"

    # 1. One-sided PSD: nhân đôi mọi bin AC có bin đối xứng âm (để bảo toàn năng lượng/phương sai).
    #    - N chẵn: bin cuối (k = N/2) là Nyquist, KHÔNG có bin đối xứng -> không nhân đôi.
    #    - N lẻ  : không có bin Nyquist; bin cuối (k = (N-1)/2) vẫn có bin đối xứng -> phải nhân đôi.
    with np.errstate(over="ignore", invalid="ignore"):
        psd_one_sided = psd_axes[0] + psd_axes[1] + psd_axes[2]
        if N % 2 == 0:
            psd_one_sided[1:-1] *= 2.0
        else:
            psd_one_sided[1:] *= 2.0
    if not np.all(np.isfinite(psd_one_sided)):
        return None, None, None, "NOT_COMPUTABLE (NONFINITE_ONE_SIDED_PSD)"

    # 2. Biên độ một phía bù Coherent Gain, không nhân đôi DC/Nyquist chẵn.
    # Lấy envelope lớn nhất trên các trục để bảo toàn đúng biên độ sóng sin 1 trục
    amp_envelope = np.hypot(np.hypot(amplitudes[0], amplitudes[1]), amplitudes[2])
    if not np.all(np.isfinite(amp_envelope)):
        return None, None, None, "NOT_COMPUTABLE (NONFINITE_AMPLITUDE)"

    return freqs, psd_one_sided, amp_envelope, "VALID"


def extract_vibration_spectral_features(acc_x, acc_y, acc_z, fs=None, rpm=None, bands_config=None,
                                        harmonic_tol_hz=None, spectral_search_band_hz=None):
    """
    Trích xuất F16 đến F24 theo Proposed Contract.
    Yêu cầu rõ ràng bands_config, harmonic_tol_hz và spectral_search_band_hz, không tự ý hardcode.
    """
    res = {}
    freqs, psd_one_sided, amp_env, status = compute_spectral_psd(acc_x, acc_y, acc_z, fs)
    if status != "VALID":
        for i in range(16, 25):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = status
        return res

    fs_value = _finite_positive_float(fs)
    nyquist = fs_value / 2.0
    f_sub = freqs[1:]
    p_sub = psd_one_sided[1:]
    a_sub = amp_env[1:]

    power_scale = float(np.max(p_sub))
    if not np.isfinite(power_scale) or power_scale <= 0:
        for i in range(16, 25):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = "NOT_COMPUTABLE (Năng lượng phổ xấp xỉ 0)"
        return res
    normalized_power = p_sub / power_scale
    power_sum = float(np.sum(normalized_power))
    if not np.isfinite(power_sum) or power_sum <= 0:
        for i in range(16, 25):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = "NOT_COMPUTABLE (Năng lượng phổ không hữu hạn)"
        return res

    # F16, F17: Dominant frequency/amplitude CHỈ trong dải tìm kiếm phổ được cấu hình
    if spectral_search_band_hz is None:
        msg = "NOT_COMPUTABLE (MISSING_SPECTRAL_SEARCH_BAND: chưa có spectral_search_band_hz được MS2/ME1 chốt)"
        res["F16"], res["F16_STATUS"] = None, msg
        res["F17"], res["F17_STATUS"] = None, msg
    else:
        s_lo, s_hi, _, err = _resolve_band(spectral_search_band_hz, nyquist)
        if err is not None:
            res["F16"], res["F16_STATUS"] = None, err
            res["F17"], res["F17_STATUS"] = None, err
        else:
            search_idx = np.flatnonzero(_band_mask(f_sub, s_lo, s_hi, True))
            if search_idx.size == 0:
                msg = f"NOT_COMPUTABLE (UNRESOLVED_BAND: không có bin FFT trong dải tìm kiếm [{s_lo:g}, {s_hi:g}] Hz)"
                res["F16"], res["F16_STATUS"] = None, msg
                res["F17"], res["F17_STATUS"] = None, msg
            else:
                idx_max = int(search_idx[np.argmax(p_sub[search_idx])])
                res["F16"] = float(f_sub[idx_max])
                res["F16_STATUS"] = "VALID"
                res["F17"] = float(a_sub[idx_max])
                res["F17_STATUS"] = "VALID"

    # F18: Spectral Centroid
    centroid_normalized = float(np.sum((f_sub / nyquist) * normalized_power) / power_sum)
    centroid = centroid_normalized * nyquist
    if np.isfinite(centroid):
        res["F18"], res["F18_STATUS"] = float(centroid), "VALID"
    else:
        res["F18"], res["F18_STATUS"] = None, "NOT_COMPUTABLE (Centroid không hữu hạn)"

    # F19: Normalized Spectral Entropy
    p_norm = normalized_power / power_sum
    p_norm = p_norm[p_norm > 1e-12]
    entropy = -np.sum(p_norm * np.log(p_norm)) / np.log(len(f_sub))
    if np.isfinite(entropy):
        res["F19"], res["F19_STATUS"] = float(entropy), "VALID"
    else:
        res["F19"], res["F19_STATUS"] = None, "NOT_COMPUTABLE (Entropy không hữu hạn)"

    # F20, F21, F22: Band Energy = sum(PSD * df) theo Bands được phê duyệt. Đơn vị: (m/s^2)^2
    if bands_config is None or not isinstance(bands_config, dict):
        for fid in ["F20", "F21", "F22"]:
            res[fid] = None
            res[f"{fid}_STATUS"] = "NOT_COMPUTABLE (Thiếu cấu hình dải tần số bands_config được duyệt)"
    else:
        df = freqs[1] - freqs[0]
        for fid, band_key in [("F20", "low"), ("F21", "mid"), ("F22", "high")]:
            band = bands_config.get(band_key)
            if band is None:
                res[fid] = None
                res[f"{fid}_STATUS"] = f"NOT_COMPUTABLE (Thiếu cấu hình dải tần {band_key})"
                continue
            f_lo, f_hi, upper_incl, err = _resolve_band(band, nyquist)
            if err is not None:
                res[fid] = None
                res[f"{fid}_STATUS"] = err
                continue
            mask = _band_mask(f_sub, f_lo, f_hi, upper_incl)
            if not np.any(mask):
                # Không có bin FFT trong dải: KHÔNG phải "năng lượng bằng 0"
                res[fid] = None
                res[f"{fid}_STATUS"] = (
                    f"NOT_COMPUTABLE (BAND_OUTSIDE_NYQUIST_OR_NO_BINS: không có bin FFT trong dải "
                    f"{band_key} [{f_lo:g}, {f_hi:g}] Hz, df={df:g} Hz)"
                )
                continue
            with np.errstate(over="ignore", invalid="ignore"):
                energy = float(np.sum(p_sub[mask]) * df)
            if np.isfinite(energy):
                res[fid] = energy
                res[f"{fid}_STATUS"] = "VALID"
            else:
                res[fid] = None
                res[f"{fid}_STATUS"] = "NOT_COMPUTABLE (Band energy không hữu hạn)"

    # F23, F24: 1X, 2X Rotational Harmonic Amplitude
    rpm_value = _finite_positive_float(rpm)
    harmonic_tol_value = _finite_positive_float(harmonic_tol_hz)
    if rpm_value is None:
        res["F23"] = None
        res["F23_STATUS"] = "NOT_COMPUTABLE (RPM phải hữu hạn và dương)"
        res["F24"] = None
        res["F24_STATUS"] = "NOT_COMPUTABLE (RPM phải hữu hạn và dương)"
    elif harmonic_tol_value is None:
        res["F23"] = None
        res["F23_STATUS"] = "NOT_COMPUTABLE (harmonic_tol_hz phải hữu hạn và dương)"
        res["F24"] = None
        res["F24_STATUS"] = "NOT_COMPUTABLE (harmonic_tol_hz phải hữu hạn và dương)"
    else:
        f1x = rpm_value / 60.0
        f2x = 2.0 * f1x
        delta = harmonic_tol_value

        for fid, harmonic, target_hz in (("F23", "1X", f1x), ("F24", "2X", f2x)):
            if not np.isfinite(target_hz) or target_hz > nyquist:
                res[fid] = None
                res[f"{fid}_STATUS"] = (
                    f"NOT_COMPUTABLE ({harmonic}_TARGET_ABOVE_NYQUIST: "
                    f"{target_hz:g} Hz > {nyquist:g} Hz)"
                )
                continue

            mask = (f_sub >= target_hz - delta) & (f_sub <= target_hz + delta)
            if np.any(mask):
                res[fid] = float(np.max(a_sub[mask]))
                res[f"{fid}_STATUS"] = "VALID"
            else:
                res[fid] = None
                res[f"{fid}_STATUS"] = (
                    f"NOT_COMPUTABLE (Không có bin trong dải {harmonic} {target_hz:.1f}Hz)"
                )

    return res
