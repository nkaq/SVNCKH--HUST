"""
Module: tests/test_synthetic_math.py
Mục đích: Bộ kiểm thử toán học & timebase chuẩn khoa học theo PROPOSED CONTRACT V0.2.
"""

import numpy as np
import pytest

from ml.features.vibration_time import extract_vibration_time_features
from ml.features.vibration_spectral import (
    extract_vibration_spectral_features,
    compute_spectral_psd,
    _one_sided_amplitude,
)
from ml.features.current import extract_current_features
from ml.features.rpm import extract_rpm_features
from ml.features.thermal import compute_motor_thermal_features
from ml.features.fusion import (
    compute_f49_median_causal_thermal_delta,
    compute_f50_synchronized_coherence_1x,
)
from ml.features.pipeline import extract_all_50_features


def test_dynamic_rms_preserves_small_variation_on_large_dc_level():
    signal = np.tile([1e16, 1e16 + 2.0], 32)
    features = extract_vibration_time_features(signal, np.zeros_like(signal), np.zeros_like(signal))

    assert features["F01_STATUS"] == "VALID"
    assert features["F01"] == 1.0


def test_dynamic_features_are_invariant_to_dc_offsets():
    rng = np.random.default_rng(20261203)
    base = rng.normal(0.0, 0.75, 256)
    shifted = base + 1e6
    zeros = np.zeros_like(base)
    original = extract_vibration_time_features(base, zeros, zeros)
    offset = extract_vibration_time_features(shifted, zeros, zeros)

    for fid in ("F01", "F04", "F05", "F08", "F09", "F13"):
        assert original[f"{fid}_STATUS"] == offset[f"{fid}_STATUS"] == "VALID"
        assert np.isclose(original[fid], offset[fid], rtol=1e-10, atol=1e-10)

    original_current = extract_current_features(
        base, fs=256.0, rpm=60.0, harmonic_tol_hz=1.0,
        current_search_band_hz=(1.0, 100.0)
    )
    offset_current = extract_current_features(
        shifted, fs=256.0, rpm=60.0, harmonic_tol_hz=1.0,
        current_search_band_hz=(1.0, 100.0)
    )
    for fid in ("F27", "F29", "F31", "F32", "F33", "F34"):
        assert original_current[f"{fid}_STATUS"] == offset_current[f"{fid}_STATUS"]
        if original_current[f"{fid}_STATUS"] == "VALID":
            assert np.isclose(
                original_current[fid], offset_current[fid], rtol=1e-9, atol=1e-9
            )


def test_1_spectral_amplitude_and_psd_scaling():
    """
    Test 1: Sửa lỗi scale biên độ và One-Sided PSD.
      Input: X = 2.0 * sin(2*pi*64*t), Y = Z = 0
      Expected:
        - F16 (dominant freq) = 64 Hz
        - F17 (dominant amplitude) ≈ 2.0 m/s^2 (bù đúng Coherent Gain, không chia sqrt(3))
        - Tích phân One-Sided PSD ≈ Variance = A^2 / 2 = 2.0 (m/s^2)^2
    """
    np.random.seed(42)
    fs = 1000.0
    N = 1000
    t = np.arange(N) / fs
    f0 = 64.0
    A = 2.0
    x = A * np.sin(2 * np.pi * f0 * t)
    zeros = np.zeros_like(x)

    freqs, psd_one_sided, amp_env, st = compute_spectral_psd(x, zeros, zeros, fs)
    assert st == "VALID"

    # 1. Kiểm tra biên độ đỉnh tại f0 = 64Hz
    idx_peak = np.argmin(np.abs(freqs - f0))
    amp_peak = amp_env[idx_peak]
    assert np.isclose(amp_peak, A, rtol=0.05), f"Biên độ đỉnh tính được {amp_peak} != {A}"

    # 2. Kiểm tra tích phân One-sided PSD bảo toàn phương sai A^2 / 2 = 2.0
    df = freqs[1] - freqs[0]
    total_psd_integral = np.sum(psd_one_sided[1:]) * df
    expected_variance = (A**2) / 2.0
    assert np.isclose(total_psd_integral, expected_variance, rtol=0.08), f"Tích phân PSD {total_psd_integral} != {expected_variance}"

    # 3. Trích xuất đầy đủ F16 - F24 có cấu hình bands
    bands_cfg = {"low": (0, 100), "mid": (100, 300), "high": (300, None)}
    spec_feats = extract_vibration_spectral_features(
        x, zeros, zeros, fs=fs, rpm=900.0, bands_config=bands_cfg, harmonic_tol_hz=2.0,
        spectral_search_band_hz=(5.0, 450.0),
    )
    assert spec_feats["F16_STATUS"] == "VALID"
    assert np.isclose(spec_feats["F16"], 64.0, atol=1.0)
    assert np.isclose(spec_feats["F17"], 2.0, rtol=0.05)
    assert spec_feats["F20_STATUS"] == "VALID"


def test_2_rpm_time_weighted_and_pulse_count_rules():
    """
    Test 2:
      a) Động cơ tăng tốc 600 RPM -> 1200 RPM: Time-weighted Mean = 900 RPM.
      b) Quy tắc đếm xung: Nếu xung < 3 -> F37 và F40 phải trả về NOT_COMPUTABLE.
    """
    t1 = [0.1 * (i + 1) for i in range(5)]
    t2 = [t1[-1] + 0.05 * (i + 1) for i in range(10)]
    pulse_times = [0.0] + t1 + t2

    feats = extract_rpm_features(pulse_times, pulses_per_rev=1)
    assert feats["F35_STATUS"] == "VALID"
    assert np.isclose(feats["F35"], 900.0, rtol=1e-2)
    assert np.isclose(feats["F38"], 600.0, atol=1.0)  # Min
    assert np.isclose(feats["F39"], 1200.0, atol=1.0)  # Max
    assert feats["F37_STATUS"] == "VALID"  # Đủ 16 xung

    # Trường hợp chỉ có 2 xung (1 chu kỳ dt) -> F37 phải NOT_COMPUTABLE
    feats_2p = extract_rpm_features([0.0, 0.1], pulses_per_rev=1)
    assert feats_2p["F35_STATUS"] == "VALID"
    assert feats_2p["F37"] is None
    assert "NOT_COMPUTABLE" in feats_2p["F37_STATUS"]
    assert feats_2p["F40"] is None


def test_3_f49_median_causal_delta_definition():
    """
    Test 3: F49 theo đúng định nghĩa Week 04:
      F49 = Median(T_motor(t_i) - T_ambient_nearest_valid(t_i)) trên các điểm trong cửa sổ.
    """
    t_motor = [45.0, 46.0, 47.0]
    t_motor_ts = [1.0, 2.0, 3.0]
    ambient_hist = [
        {"t": 0.5, "val": 25.0},
        {"t": 1.5, "val": 25.0},
        {"t": 2.5, "val": 25.0},
    ]
    # Tại t=1.0: amb=25.0 -> delta = 20.0
    # Tại t=2.0: amb=25.0 -> delta = 21.0
    # Tại t=3.0: amb=25.0 -> delta = 22.0
    # Median({20.0, 21.0, 22.0}) = 21.0
    delta, st = compute_f49_median_causal_thermal_delta(
        t_motor, t_motor_ts, ambient_hist, ttl_sec=2.0
    )
    assert st == "VALID"
    assert np.isclose(delta, 21.0)

    # Thiếu TTL config -> NOT_COMPUTABLE
    _, st_no_ttl = compute_f49_median_causal_thermal_delta(t_motor, t_motor_ts, ambient_hist, ttl_sec=None)
    assert "NOT_COMPUTABLE" in st_no_ttl


def test_4_f50_synchronization_and_welch_segments():
    """
    Test 4:
      a) F50 kiểm tra đồng bộ thực sự: nếu lệch thời gian > sync_tolerance -> SYNC_FAILED.
      b) F50 kiểm tra số segments Welch: nếu segments < 3 -> NOT_COMPUTABLE.
    """
    np.random.seed(42)
    fs = 1000.0
    N = 1000
    t = np.arange(N) / fs
    f1x = 15.0

    shared = np.sin(2 * np.pi * f1x * t)
    vib = shared + 0.05 * np.random.randn(N)
    cur = 2.0 * shared + 0.05 * np.random.randn(N)

    # 1. Đồng bộ hoàn hảo (dt = 0 us)
    coh, st = compute_f50_synchronized_coherence_1x(
        vib, t, cur, t, fs_vib=fs, fs_cur=fs, rpm=900.0, sync_tolerance_us=1000.0, harmonic_tol_hz=2.0
    )
    assert st == "VALID"
    assert coh > 0.85

    # 2. Hai dòng tín hiệu lệch nhau 50 ms (50,000 us > ngưỡng 1,000 us) -> Phải bắt SYNC_FAILED
    t_skewed = t + 0.05
    coh_fail, st_fail = compute_f50_synchronized_coherence_1x(
        vib, t, cur, t_skewed, fs_vib=fs, fs_cur=fs, rpm=900.0, sync_tolerance_us=1000.0, harmonic_tol_hz=2.0
    )
    assert coh_fail is None
    assert "SYNC_FAILED" in st_fail


def test_5_thermal_slope_in_celsius_per_minute():
    """
    Test 5: F43 và F47 tính tốc độ tăng nhiệt theo °C/min (nhân 60.0).
    """
    # Tăng 1 °C trong 60 giây -> Tốc độ đúng = 1.0 °C/min
    temps = [40.0, 41.0]
    ts = [0.0, 60.0]
    res = compute_motor_thermal_features(temps, timestamps_sec=ts)
    assert res["F43_STATUS"] == "VALID"
    assert np.isclose(res["F43"], 1.0, atol=1e-3)


def test_6_pipeline_full_50_with_explicit_configs():
    """
    Test 6: Kiểm tra pipeline chạy đủ 50 features với configs rõ ràng, không dùng giá trị bịa số.
    """
    np.random.seed(42)
    N = 500
    fs = 1000.0
    t = np.arange(N) / fs
    ts_sec = t.tolist()

    packet = {
        "acc_x": (0.5 * np.sin(2 * np.pi * 30.0 * t)).tolist(),
        "acc_y": (0.3 * np.cos(2 * np.pi * 30.0 * t)).tolist(),
        "acc_z": (0.2 * np.sin(2 * np.pi * 60.0 * t)).tolist(),
        "vib_timestamps_sec": ts_sec,
        "fs_vib": fs,
        "current": (2.5 * np.sin(2 * np.pi * 50.0 * t)).tolist(),
        "cur_timestamps_sec": ts_sec,
        "fs_cur": fs,
        "pulse_timestamps_sec": [i * 0.0333 for i in range(15)],
        "temp_motor": [42.0, 42.5, 43.0],
        "temp_motor_timestamps_sec": [0.1, 0.2, 0.3],
        "temp_ambient_history": [{"t": 0.05, "val": 25.0}],
        "ambient_temp_samples": [25.0, 25.1],
        "ambient_humidity_samples": [60.0, 60.2],
        "ambient_timestamps_sec": [0.1, 0.3],
    }

    config = {
        "pulses_per_revolution": 1,
        "ttl_sec": 3.0,
        "sync_tolerance_us": 1000.0,
        "bands_config": {"low": (0, 100), "mid": (100, 300), "high": (300, None)},
        "harmonic_tol_hz": 2.0,
        "spectral_search_band_hz": (5.0, 450.0),
        "current_search_band_hz": (40.0, 60.0),
    }

    features, validity_mask, metadata = extract_all_50_features(packet, config)
    assert metadata["total_features"] == 50
    assert metadata["valid_features_count"] == 50
    assert metadata["validity_percentage"] == 100.0

    # Thiếu spectral_search_band_hz -> chỉ F16/F17 NOT_COMPUTABLE, 48 feature còn lại không bị ảnh hưởng
    config_no_band = {k: v for k, v in config.items() if k != "spectral_search_band_hz"}
    features2, mask2, meta2 = extract_all_50_features(packet, config_no_band)
    assert features2["F16"] is None and features2["F17"] is None
    assert "MISSING_SPECTRAL_SEARCH_BAND" in features2["F16_STATUS"]
    assert mask2["F16"] == 0 and mask2["F17"] == 0
    assert meta2["valid_features_count"] == 48


# ---------------------------------------------------------------------------
# Các test cho các điểm sửa theo review
# ---------------------------------------------------------------------------

def test_7_f20_f22_are_integrated_energy_in_m_s2_squared():
    """
    F20-F22 = sum(PSD * df) -> đơn vị (m/s^2)^2 (không còn /Hz).
    Dùng df = 0.5 Hz (N=2000, fs=1000) để test KHÔNG vô nghĩa: nếu quên nhân df thì kết quả gấp đôi.
    Sine A=2 -> phương sai A^2/2 = 2.0 (m/s^2)^2 nằm trọn trong dải low.
    """
    fs, N, A, f0 = 1000.0, 2000, 2.0, 64.0
    t = np.arange(N) / fs
    x = A * np.sin(2 * np.pi * f0 * t)
    zeros = np.zeros_like(x)
    bands = {"low": (0, 100), "mid": (100, 300), "high": (300, None)}
    feats = extract_vibration_spectral_features(
        x, zeros, zeros, fs=fs, rpm=900.0, bands_config=bands, harmonic_tol_hz=2.0,
        spectral_search_band_hz=(5.0, 450.0),
    )
    assert feats["F20_STATUS"] == "VALID"
    assert np.isclose(feats["F20"], A**2 / 2.0, rtol=0.05)  # 2.0, không phải 4.0
    assert feats["F21"] < 0.02 and feats["F22"] < 0.02


def test_7b_bands_tile_the_whole_spectrum_including_nyquist_bin():
    """Low+Mid+High (high mở tới Nyquist) phải bằng tổng năng lượng mọi bin > 0 Hz (kể cả bin Nyquist)."""
    rng = np.random.default_rng(1)
    fs, N = 1000.0, 1000
    ax = [rng.standard_normal(N) for _ in range(3)]
    freqs, psd, _, st = compute_spectral_psd(*ax, fs)
    assert st == "VALID"
    total = np.sum(psd[1:]) * (freqs[1] - freqs[0])
    bands = {"low": (0, 100), "mid": (100, 300), "high": (300, None)}
    f = extract_vibration_spectral_features(*ax, fs=fs, bands_config=bands, spectral_search_band_hz=(5.0, 450.0))
    assert np.isclose(f["F20"] + f["F21"] + f["F22"], total, rtol=1e-9)


def test_8_band_without_fft_bins_is_not_computable_not_zero():
    """Band ngoài Nyquist / không có bin / cấu hình sai -> None + NOT_COMPUTABLE, KHÔNG trả 0.0 VALID."""
    rng = np.random.default_rng(2)
    fs, N = 1000.0, 1000  # Nyquist 500 Hz, df = 1 Hz
    ax = [rng.standard_normal(N) for _ in range(3)]

    bands = {
        "low": (0, 100),                 # hợp lệ
        "mid": (100.2, 100.8),           # nằm giữa hai bin (100 và 101 Hz) -> không có bin
        "high": (600, 800),              # vượt Nyquist
    }
    f = extract_vibration_spectral_features(*ax, fs=fs, bands_config=bands, spectral_search_band_hz=(5.0, 450.0))
    assert f["F20_STATUS"] == "VALID" and f["F20"] > 0
    assert f["F21"] is None and "NOT_COMPUTABLE" in f["F21_STATUS"] and "NO_BINS" in f["F21_STATUS"]
    assert f["F22"] is None and "NOT_COMPUTABLE" in f["F22_STATUS"] and "OUTSIDE_NYQUIST" in f["F22_STATUS"]

    # Band vượt Nyquist một phần cũng không được cắt âm thầm
    f2 = extract_vibration_spectral_features(
        *ax, fs=fs, bands_config={"low": (0, 100), "mid": (100, 300), "high": (300, 800)},
        spectral_search_band_hz=(5.0, 450.0))
    assert f2["F22"] is None and "OUTSIDE_NYQUIST" in f2["F22_STATUS"]

    # Cấu hình sai: f_min >= f_max
    f3 = extract_vibration_spectral_features(
        *ax, fs=fs, bands_config={"low": (200, 100), "mid": (100, 300), "high": (300, None)},
        spectral_search_band_hz=(5.0, 450.0))
    assert f3["F20"] is None and "INVALID_BAND" in f3["F20_STATUS"]
    assert f3["F21_STATUS"] == "VALID" and f3["F22_STATUS"] == "VALID"


def test_9_f16_f17_search_only_inside_spectral_search_band():
    """F16/F17 chỉ tìm đỉnh trong [f_lo, f_hi]; đỉnh mạnh hơn nằm ngoài dải không được thắng."""
    fs, N = 1000.0, 1000
    t = np.arange(N) / fs
    x = 5.0 * np.sin(2 * np.pi * 200.0 * t) + 1.0 * np.sin(2 * np.pi * 30.0 * t)
    zeros = np.zeros_like(x)

    f = extract_vibration_spectral_features(x, zeros, zeros, fs=fs, spectral_search_band_hz=(10.0, 100.0))
    assert f["F16_STATUS"] == "VALID" and f["F17_STATUS"] == "VALID"
    assert np.isclose(f["F16"], 30.0, atol=1.0)
    assert np.isclose(f["F17"], 1.0, rtol=0.05)

    # Dải rộng chứa cả 200 Hz -> đỉnh 200 Hz thắng (chứng minh dải thật sự quyết định kết quả)
    f_wide = extract_vibration_spectral_features(x, zeros, zeros, fs=fs, spectral_search_band_hz=(10.0, 450.0))
    assert np.isclose(f_wide["F16"], 200.0, atol=1.0)

    # Thiếu cấu hình -> NOT_COMPUTABLE, không tự đoán dải
    f_none = extract_vibration_spectral_features(x, zeros, zeros, fs=fs)
    assert f_none["F16"] is None and "MISSING_SPECTRAL_SEARCH_BAND" in f_none["F16_STATUS"]
    assert f_none["F17"] is None and "MISSING_SPECTRAL_SEARCH_BAND" in f_none["F17_STATUS"]

    # Dải không có bin / vượt Nyquist
    f_nobin = extract_vibration_spectral_features(x, zeros, zeros, fs=fs, spectral_search_band_hz=(30.2, 30.8))
    assert f_nobin["F16"] is None and "UNRESOLVED_BAND" in f_nobin["F16_STATUS"]
    f_out = extract_vibration_spectral_features(x, zeros, zeros, fs=fs, spectral_search_band_hz=(600.0, 700.0))
    assert f_out["F16"] is None and "NOT_COMPUTABLE" in f_out["F16_STATUS"]


@pytest.mark.parametrize("N", [1000, 999, 1001, 998])
def test_10_one_sided_psd_conserves_energy_for_even_and_odd_N(N):
    """
    Parseval: sum(PSD_one_sided) * df == sum_axes sum((x_dyn * w)^2) / sum(w^2), chính xác cho cả N chẵn và N lẻ.
    (N lẻ không có bin Nyquist nên bin cuối cũng phải nhân 2.)
    """
    rng = np.random.default_rng(0)
    fs = 1000.0
    ax = [rng.standard_normal(N) for _ in range(3)]
    freqs, psd, _, st = compute_spectral_psd(*ax, fs)
    assert st == "VALID"
    w = np.hanning(N)
    expected = sum(np.sum(((a - a.mean()) * w) ** 2) for a in ax) / np.sum(w ** 2)
    got = np.sum(psd) * (fs / N)
    assert np.isclose(got, expected, rtol=1e-9)


@pytest.mark.parametrize(
    "N,expected_scale",
    [
        (256, [1.0] + [2.0] * 127 + [1.0]),
        (255, [1.0] + [2.0] * 127),
    ],
    ids=["even-dc-and-nyquist-excluded", "odd-dc-only-excluded"],
)
def test_one_sided_amplitude_scales_dc_and_ac_bins_by_fft_parity(N, expected_scale):
    amplitudes = _one_sided_amplitude(np.ones(N // 2 + 1), sum_w=1.0, n_samples=N)

    assert np.allclose(amplitudes, expected_scale)


@pytest.mark.parametrize("N", [256, 255], ids=["even", "odd"])
def test_f17_f23_f24_and_f34_amplitudes_match_bin_centered_sinusoids(N):
    fs = 128.0
    freq_1x = 20 * fs / N
    freq_2x = 40 * fs / N
    t = np.arange(N) / fs
    vibration = 1.25 * np.sin(2 * np.pi * freq_1x * t) + 0.75 * np.sin(2 * np.pi * freq_2x * t)
    zeros = np.zeros_like(vibration)
    rpm = freq_1x * 60.0

    vibration_features = extract_vibration_spectral_features(
        vibration,
        zeros,
        zeros,
        fs=fs,
        rpm=rpm,
        harmonic_tol_hz=0.1,
        spectral_search_band_hz=(freq_1x - 0.2, freq_1x + 0.2),
    )
    current_features = extract_current_features(
        4.0 + 0.8 * np.cos(2 * np.pi * freq_1x * t),
        fs=fs,
        rpm=rpm,
        harmonic_tol_hz=0.1,
    )

    assert vibration_features["F17_STATUS"] == "VALID"
    assert np.isclose(vibration_features["F17"], 1.25, rtol=0.02)
    assert vibration_features["F23_STATUS"] == "VALID"
    assert np.isclose(vibration_features["F23"], 1.25, rtol=0.02)
    assert vibration_features["F24_STATUS"] == "VALID"
    assert np.isclose(vibration_features["F24"], 0.75, rtol=0.02)
    assert current_features["F34_STATUS"] == "VALID"
    assert np.isclose(current_features["F34"], 0.8, rtol=0.02)


def test_nyquist_cosine_amplitude_is_not_doubled():
    fs, N, amplitude = 128.0, 256, 1.5
    nyquist_cosine = amplitude * (-1.0) ** np.arange(N)
    zeros = np.zeros_like(nyquist_cosine)

    freqs, _, amp_env, status = compute_spectral_psd(nyquist_cosine, zeros, zeros, fs)
    vibration_features = extract_vibration_spectral_features(
        nyquist_cosine,
        zeros,
        zeros,
        fs=fs,
        rpm=1920.0,
        harmonic_tol_hz=0.1,
        spectral_search_band_hz=(60.0, fs / 2.0),
    )
    current_features = extract_current_features(
        4.0 + nyquist_cosine,
        fs=fs,
        rpm=3840.0,
        harmonic_tol_hz=0.1,
    )

    assert status == "VALID"
    assert freqs[-1] == fs / 2.0
    assert np.isclose(amp_env[-1], amplitude, rtol=1e-12)
    assert vibration_features["F17_STATUS"] == "VALID"
    assert np.isclose(vibration_features["F17"], amplitude, rtol=1e-12)
    assert vibration_features["F24_STATUS"] == "VALID"
    assert np.isclose(vibration_features["F24"], amplitude, rtol=1e-12)
    assert current_features["F34_STATUS"] == "VALID"
    assert np.isclose(current_features["F34"], amplitude, rtol=1e-12)


def test_11_f50_requires_matching_sampling_rates_and_lengths():
    """F50 phải kiểm fs_cur; timestamps 'tình cờ' khớp nhưng fs khác nhau vẫn phải bị từ chối."""
    np.random.seed(42)
    fs, N = 1000.0, 1000
    t = np.arange(N) / fs
    shared = np.sin(2 * np.pi * 15.0 * t)
    vib = shared + 0.05 * np.random.randn(N)
    cur = 2.0 * shared + 0.05 * np.random.randn(N)
    kw = dict(rpm=900.0, sync_tolerance_us=1000.0, harmonic_tol_hz=2.0)

    coh, st = compute_f50_synchronized_coherence_1x(vib, t, cur, t, fs_vib=1000.0, fs_cur=1000.0, **kw)
    assert st == "VALID" and coh > 0.85

    coh, st = compute_f50_synchronized_coherence_1x(vib, t, cur, t, fs_vib=1000.0, fs_cur=800.0, **kw)
    assert coh is None and "SAMPLING_RATE_MISMATCH" in st

    coh, st = compute_f50_synchronized_coherence_1x(vib, t, cur, t, fs_vib=1000.0, fs_cur=None, **kw)
    assert coh is None and "NOT_COMPUTABLE" in st and "fs_cur" in st

    # Hai luồng khác độ dài: ghép cặp theo chỉ số sẽ lệch -> không cắt âm thầm về min(N)
    coh, st = compute_f50_synchronized_coherence_1x(vib, t, cur[:900], t[:900], fs_vib=1000.0, fs_cur=1000.0, **kw)
    assert coh is None and "LENGTH_MISMATCH" in st


def test_12_f36_is_time_weighted_median_not_pulse_median():
    """
    Xung tại t = 0, 1.0, 1.1, 1.2, 1.3 s (PPR=1): RPM tức thời = [60, 600, 600, 600], dt = [1.0, 0.1, 0.1, 0.1].
    Median theo số xung = 600; median theo thời gian = 60 (khoảng 60 RPM chiếm 1.0/1.3 tổng thời gian).
    """
    feats = extract_rpm_features([0.0, 1.0, 1.1, 1.2, 1.3], pulses_per_rev=1)
    assert feats["F36_STATUS"] == "VALID"
    assert np.isclose(feats["F36"], 60.0, atol=1e-6)
    assert not np.isclose(feats["F36"], float(np.median([60.0, 600.0, 600.0, 600.0])))

    # Đúng 50% thời gian: lấy trung bình với giá trị kế tiếp. dt = [0.1, 0.1, 0.2] -> RPM = [600, 600, 300]
    feats_half = extract_rpm_features([0.0, 0.1, 0.2, 0.4], pulses_per_rev=1)
    assert np.isclose(feats_half["F36"], 450.0, atol=1e-6)

    # Tốc độ không đổi -> median = giá trị đó
    feats_const = extract_rpm_features([0.0, 0.1, 0.2, 0.3, 0.4], pulses_per_rev=1)
    assert np.isclose(feats_const["F36"], 600.0, atol=1e-6)


@pytest.mark.parametrize(
    "timestamps",
    [
        [0.0, np.nan, 1.0],
        [0.0, np.inf, 2.0],
        [-np.inf, 0.0, 1.0],
        [0.0, 1e-320, 2e-320],
        [-1e308, 1e308],
    ],
)
def test_rpm_rejects_non_finite_timestamps_intervals_and_results(timestamps):
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        features = extract_rpm_features(timestamps, pulses_per_rev=1)

    for index in range(35, 41):
        fid = f"F{index:02d}"
        assert features[fid] is None
        assert "NOT_COMPUTABLE" in features[f"{fid}_STATUS"]


def test_rpm_extreme_finite_intervals_produce_stable_finite_statistics():
    features = extract_rpm_features([0.0, 1e-200, 3e-200], pulses_per_rev=1)

    assert features["F35_STATUS"] == "VALID"
    assert np.isclose(features["F35"], 4e201)
    assert features["F37_STATUS"] == "VALID"
    assert np.isclose(features["F37"], np.sqrt(2) * 1e201)
    assert features["F40_STATUS"] == "VALID"
    assert np.isclose(features["F40"], np.sqrt(2) / 4)


def test_f34_low_rpm_does_not_use_dc_bin():
    fs = 1000.0
    t = np.arange(1000) / fs
    current = 5.0 + 0.1 * np.sin(2 * np.pi * t)

    features = extract_current_features(current, fs=fs, rpm=6.0, harmonic_tol_hz=0.5)

    assert features["F34"] is None
    assert "NOT_COMPUTABLE" in features["F34_STATUS"]

@pytest.mark.parametrize("timestamps", [[0, np.nan], [0, np.inf], [0, 0], [1, 0]])
def test_f49_rejects_bad_motor_timebase_through_pipeline(timestamps):
    packet = {"temp_motor": [40, 41], "temp_motor_timestamps_sec": timestamps,
              "temp_ambient_history": [{"t": 0, "val": 25}]}
    features, mask, _ = extract_all_50_features(packet, {"ttl_sec": 2})
    assert features["F49"] is None
    assert "INVALID_TIMEBASE" in features["F49_STATUS"]
    assert mask["F49"] == 0


@pytest.mark.parametrize("ambient", [
    [{"t": 0, "val": np.inf}],
    [{"t": np.nan, "val": 25}],
    [{"t": 0, "val": 25}, {"t": 0, "val": 26}],
])
def test_f49_rejects_bad_ambient_history(ambient):
    value, status = compute_f49_median_causal_thermal_delta([40], [1], ambient, ttl_sec=2)
    assert value is None
    assert "INVALID_AMBIENT_HISTORY" in status


@pytest.mark.parametrize("failure", ["duplicate", "backward", "shared_gap", "nan", "inf_signal"])
def test_f50_rejects_bad_signals_and_grids(failure):
    times = np.arange(500) / 1000
    x = np.sin(2 * np.pi * 15 * times)
    if failure == "duplicate":
        times[200] = times[199]
    elif failure == "backward":
        times[200] = times[198]
    elif failure == "shared_gap":
        times[200:] += 0.001
    elif failure == "nan":
        times[200] = np.nan
    else:
        x[200] = np.inf
    value, status = compute_f50_synchronized_coherence_1x(
        x, times, x, times, 1000, 1000, 900, sync_tolerance_us=1000, harmonic_tol_hz=2
    )
    assert value is None
    assert ("INVALID_SIGNAL" if failure == "inf_signal" else "INVALID_TIMEBASE") in status


def test_mismatched_vibration_axes_block_vector_and_spectral_features():
    x = np.sin(np.arange(256))
    time = extract_vibration_time_features(x, x[:-1], x)
    spectrum = extract_vibration_spectral_features(x, x[:-1], x, fs=1000)
    assert time["F01_STATUS"] == "VALID"
    for fid in ("F04", "F08", "F12"):
        assert time[fid] is None
        assert "LENGTH_MISMATCH" in time[f"{fid}_STATUS"]
    assert all("LENGTH_MISMATCH" in spectrum[f"F{i}_STATUS"] for i in range(16, 25))


def test_f33_ignores_stronger_peak_outside_explicit_band():
    t = np.arange(1000) / 1000
    x = np.sin(2 * np.pi * 40 * t) + 10 * np.sin(2 * np.pi * 200 * t)
    assert extract_current_features(x, fs=1000, current_search_band_hz=(30, 50))["F33"] == 40
    for band in (None, (np.nan, 50), (80, 40), (10, 501), (0, 0.2), (40.1, 40.9)):
        result = extract_current_features(x, fs=1000, current_search_band_hz=band)
        assert result["F33"] is None
        assert result["F33_STATUS"].startswith("NOT_COMPUTABLE")


def test_f33_one_sided_psd_does_not_double_nyquist():
    fs = 1024
    t = np.arange(fs) / fs
    current = np.sin(2 * np.pi * 400 * t) + 0.6 * np.cos(2 * np.pi * 512 * t)
    result = extract_current_features(current, fs=fs, current_search_band_hz=(395, 512))
    # Nyquist has the larger FFT magnitude, while one-sided PSD doubles the 400 Hz bin.
    assert result["F33_STATUS"] == "VALID"
    assert result["F33"] == 400


@pytest.mark.parametrize("pulses_per_rev", [np.inf, np.nan, True, False, -1, 0, 1.5])
def test_rpm_rejects_invalid_pulses_per_revolution(pulses_per_rev):
    features = extract_rpm_features([0.0, 0.1, 0.2], pulses_per_rev=pulses_per_rev)

    for index in range(35, 41):
        fid = f"F{index:02d}"
        assert features[fid] is None
        assert "NOT_COMPUTABLE" in features[f"{fid}_STATUS"]


@pytest.mark.parametrize("timestamps", [[[0.0, 1.0], [2.0, 3.0]], [0.0, "not-a-number"]])
def test_rpm_rejects_bad_timestamp_shape_or_conversion(timestamps):
    features = extract_rpm_features(timestamps, pulses_per_rev=1)

    for index in range(35, 41):
        fid = f"F{index:02d}"
        assert features[fid] is None
        assert "NOT_COMPUTABLE" in features[f"{fid}_STATUS"]


@pytest.mark.parametrize(
    "parameter,value",
    [
        ("rpm", np.nan), ("rpm", np.inf), ("rpm", 0), ("rpm", -1),
        ("fs", np.nan), ("fs", np.inf), ("fs", 0), ("fs", -1), ("fs", "invalid"),
        ("harmonic_tol_hz", np.nan), ("harmonic_tol_hz", np.inf),
        ("harmonic_tol_hz", 0), ("harmonic_tol_hz", -1),
    ],
)
def test_f34_rejects_non_finite_or_non_positive_configuration(parameter, value):
    t = np.arange(256) / 128.0
    current = np.cos(2 * np.pi * 20 * t)
    config = {"rpm": 1200.0, "fs": 128.0, "harmonic_tol_hz": 0.5}
    config[parameter] = value

    features = extract_current_features(current, **config)

    assert features["F34"] is None
    assert "NOT_COMPUTABLE" in features["F34_STATUS"]


def test_f34_rejects_target_above_nyquist_even_if_tolerance_overlaps_valid_bins():
    fs = 128.0
    t = np.arange(256) / fs
    current = np.cos(2 * np.pi * 64 * t)

    features = extract_current_features(current, fs=fs, rpm=3870.0, harmonic_tol_hz=1.0)

    assert features["F34"] is None
    assert "NOT_COMPUTABLE" in features["F34_STATUS"]
    assert "NYQUIST" in features["F34_STATUS"]


@pytest.mark.parametrize(
    "rpm,harmonic_tol_hz",
    [(3840.0, 0.5), (1200.0, 0.5)],
    ids=["exactly-at-nyquist", "ordinary-valid-target"],
)
def test_f34_accepts_nyquist_boundary_and_ordinary_target(rpm, harmonic_tol_hz):
    fs = 128.0
    t = np.arange(256) / fs
    target_hz = rpm / 60.0
    current = np.cos(2 * np.pi * target_hz * t)

    features = extract_current_features(current, fs=fs, rpm=rpm, harmonic_tol_hz=harmonic_tol_hz)

    assert features["F34_STATUS"] == "VALID"
    assert np.isfinite(features["F34"])


@pytest.mark.parametrize("parameter,value", [
    ("rpm", np.nan), ("rpm", np.inf), ("rpm", 0), ("rpm", -1),
    ("harmonic_tol_hz", np.nan), ("harmonic_tol_hz", np.inf),
    ("harmonic_tol_hz", 0), ("harmonic_tol_hz", -1),
])
def test_vibration_harmonics_reject_non_finite_or_non_positive_configuration(parameter, value):
    fs = 128.0
    t = np.arange(256) / fs
    signal = np.sin(2 * np.pi * 20 * t)
    config = {"fs": fs, "rpm": 1200.0, "harmonic_tol_hz": 0.5}
    config[parameter] = value

    features = extract_vibration_spectral_features(signal, np.zeros_like(signal), np.zeros_like(signal), **config)

    for fid in ("F23", "F24"):
        assert features[fid] is None
        assert "NOT_COMPUTABLE" in features[f"{fid}_STATUS"]


def test_f23_and_f24_nyquist_validation_is_independent():
    fs = 128.0
    t = np.arange(256) / fs
    signal = np.sin(2 * np.pi * 35 * t)

    # 1X is representable, but 2X is above Nyquist; its tolerance overlaps valid bins.
    f24_out = extract_vibration_spectral_features(
        signal, np.zeros_like(signal), np.zeros_like(signal),
        fs=fs, rpm=2100.0, harmonic_tol_hz=10.0,
    )
    assert f24_out["F23_STATUS"] == "VALID"
    assert f24_out["F24"] is None
    assert "NYQUIST" in f24_out["F24_STATUS"]

    # 1X itself is above Nyquist; neither feature may become valid from overlapping bins.
    f23_out = extract_vibration_spectral_features(
        signal, np.zeros_like(signal), np.zeros_like(signal),
        fs=fs, rpm=3900.0, harmonic_tol_hz=2.0,
    )
    for fid in ("F23", "F24"):
        assert f23_out[fid] is None
        assert "NYQUIST" in f23_out[f"{fid}_STATUS"]


def test_f23_and_f24_accept_nyquist_boundary_and_ordinary_targets():
    fs = 128.0
    t = np.arange(256) / fs
    signal = np.sin(2 * np.pi * 20 * t)

    ordinary = extract_vibration_spectral_features(
        signal, np.zeros_like(signal), np.zeros_like(signal),
        fs=fs, rpm=1200.0, harmonic_tol_hz=0.5,
    )
    assert ordinary["F23_STATUS"] == "VALID"
    assert ordinary["F24_STATUS"] == "VALID"

    at_nyquist = extract_vibration_spectral_features(
        signal, np.zeros_like(signal), np.zeros_like(signal),
        fs=fs, rpm=1920.0, harmonic_tol_hz=0.5,
    )
    assert at_nyquist["F23_STATUS"] == "VALID"
    assert at_nyquist["F24_STATUS"] == "VALID"
