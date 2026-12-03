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
        f_lo = float(band[0])
        f_hi = float(nyquist) if band[1] is None else float(band[1])
    except (TypeError, ValueError, OverflowError, IndexError, KeyError):
        return None, None, False, "NOT_COMPUTABLE (INVALID_BAND: cần cặp (f_min, f_max) dạng số)"

    if not (np.isfinite(f_lo) and np.isfinite(f_hi)) or f_lo < 0 or f_hi <= f_lo:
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
    if fs is None or not np.isfinite(fs) or fs <= 0:
        return None, None, None, "NOT_COMPUTABLE (Thiếu tần số lấy mẫu fs hoặc fs <= 0)"

    axes = []
    for axis_sig in [acc_x, acc_y, acc_z]:
        if axis_sig is None:
            return None, None, None, "NOT_COMPUTABLE (Một trong 3 trục rỗng/None)"
        try:
            arr = np.asarray(axis_sig, dtype=float)
        except (TypeError, ValueError, OverflowError):
            return None, None, None, "NOT_COMPUTABLE (INVALID_VIBRATION_AXIS)"
        if arr.ndim != 1:
            return None, None, None, "NOT_COMPUTABLE (INVALID_SIGNAL_SHAPE)"
        if np.any(np.isnan(arr)) or np.any(np.isinf(arr)):
            return None, None, None, "NOT_COMPUTABLE (Tín hiệu chứa NaN/Inf)"
        axes.append(arr)
    acc_x, acc_y, acc_z = axes

    N = len(acc_x)
    if not N == len(acc_y) == len(acc_z):
        return None, None, None, "NOT_COMPUTABLE (LENGTH_MISMATCH: vibration axes)"
    if N < 128:
        return None, None, None, f"NOT_COMPUTABLE (Số mẫu {N} < 128 không đủ làm FFT)"

    # Cửa sổ Hanning
    w = np.hanning(N)
    sum_w = np.sum(w)
    sum_w_sq = np.sum(w**2)

    # FFT từng trục độc lập (khử DC)
    freqs = np.fft.rfftfreq(N, d=1.0 / fs)
    fft_x = np.fft.rfft((acc_x - np.mean(acc_x)) * w)
    fft_y = np.fft.rfft((acc_y - np.mean(acc_y)) * w)
    fft_z = np.fft.rfft((acc_z - np.mean(acc_z)) * w)

    # 1. One-sided PSD: nhân đôi mọi bin AC có bin đối xứng âm (để bảo toàn năng lượng/phương sai).
    #    - N chẵn: bin cuối (k = N/2) là Nyquist, KHÔNG có bin đối xứng -> không nhân đôi.
    #    - N lẻ  : không có bin Nyquist; bin cuối (k = (N-1)/2) vẫn có bin đối xứng -> phải nhân đôi.
    psd_raw = (np.abs(fft_x)**2 + np.abs(fft_y)**2 + np.abs(fft_z)**2) / (fs * sum_w_sq)
    psd_one_sided = np.copy(psd_raw)
    if N % 2 == 0:
        psd_one_sided[1:-1] *= 2.0
    else:
        psd_one_sided[1:] *= 2.0

    # 2. Biên độ một phía bù Coherent Gain, không nhân đôi DC/Nyquist chẵn.
    # Lấy envelope lớn nhất trên các trục để bảo toàn đúng biên độ sóng sin 1 trục
    amp_x = _one_sided_amplitude(fft_x, sum_w, N)
    amp_y = _one_sided_amplitude(fft_y, sum_w, N)
    amp_z = _one_sided_amplitude(fft_z, sum_w, N)
    amp_envelope = np.sqrt(amp_x**2 + amp_y**2 + amp_z**2)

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

    nyquist = fs / 2.0
    f_sub = freqs[1:]
    p_sub = psd_one_sided[1:]
    a_sub = amp_env[1:]

    total_power = np.sum(p_sub)
    if total_power <= 1e-12:
        for i in range(16, 25):
            fid = f"F{i:02d}"
            res[fid] = None
            res[f"{fid}_STATUS"] = "NOT_COMPUTABLE (Năng lượng phổ xấp xỉ 0)"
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
    res["F18"] = float(np.sum(f_sub * p_sub) / total_power)
    res["F18_STATUS"] = "VALID"

    # F19: Normalized Spectral Entropy
    p_norm = p_sub / total_power
    p_norm = p_norm[p_norm > 1e-12]
    entropy = -np.sum(p_norm * np.log(p_norm)) / np.log(len(f_sub))
    res["F19"] = float(entropy)
    res["F19_STATUS"] = "VALID"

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
            res[fid] = float(np.sum(p_sub[mask]) * df)
            res[f"{fid}_STATUS"] = "VALID"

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
