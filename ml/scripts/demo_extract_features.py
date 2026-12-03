"""
Script: scripts/demo_extract_features.py
Mục đích: Chạy thử toàn bộ Pipeline trích xuất 50 features theo PROPOSED CONTRACT V0.2.

LƯU Ý: Các giá trị trong `config` bên dưới (pulses_per_revolution, ttl_sec, sync_tolerance_us, bands_config,
harmonic_tol_hz, spectral_search_band_hz, current_search_band_hz) là THAM SỐ DEMO CHO DỮ LIỆU SYNTHETIC, KHÔNG phải giá trị đã được
MS2/EE2/ME1 phê duyệt. Thư viện không có default cho các tham số này.
"""

import os
import sys
import pandas as pd
import numpy as np

# Thêm đường dẫn gốc vào sys.path để import ml
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from ml.features.pipeline import extract_all_50_features
from ml.preprocessing.qc import check_signal_qc, evaluate_timebase_qc


def run_demo(csv_file_path):
    print("=" * 80)
    print(f" DEMO PIPELINE 50 FEATURES (PROPOSED V0.2): {os.path.basename(csv_file_path)}")
    print("=" * 80)

    dht_path = csv_file_path.replace(".csv", "_dht22_events.csv")
    for p in (csv_file_path, dht_path):
        if not os.path.exists(p):
            print(f"Lỗi: Không tìm thấy file {p} (chạy scripts/generate_synthetic_dataset.py trước)")
            return

    df = pd.read_csv(csv_file_path)
    df_dht = pd.read_csv(dht_path)
    print(f"1. Đã đọc file: {len(df)} mẫu dữ liệu ({len(df)/1000.0:.1f} giây), {len(df_dht)} lần đọc DHT22")

    # 2. Kiểm tra QC sơ bộ (tín hiệu + timebase)
    channel_qc = {
        name: check_signal_qc(df[name].values)
        for name in ("acc_x", "acc_y", "acc_z", "current")
    }
    tb = evaluate_timebase_qc(df["sample_index"].values, df["timestamp_us"].values, session_id="DEMO_SESSION")
    print(f"2. Kiểm tra chất lượng (QC):")
    for name, (_, status, _) in channel_qc.items():
        print(f"   - {name:<10}: {status}")
    print(f"   - Timebase    : {tb['status']} (coverage={tb['coverage']:.4f}, contiguous={tb['contiguous']})")
    thermal_ok = (
        np.all(np.isfinite(df["temp_motor"].values))
        and np.all((-20.0 <= df["temp_motor"].values) & (df["temp_motor"].values <= 180.0))
    )
    dht_values_ok = (
        np.all(np.isfinite(df_dht["temp_ambient"].values))
        and np.all((-40.0 <= df_dht["temp_ambient"].values) & (df_dht["temp_ambient"].values <= 80.0))
        and np.all(np.isfinite(df_dht["humidity_ambient"].values))
        and np.all((0.0 <= df_dht["humidity_ambient"].values) & (df_dht["humidity_ambient"].values <= 100.0))
    )
    dht_timestamps = df_dht["timestamp_us"].values
    dht_timebase_ok = (
        dht_timestamps.ndim == 1
        and np.all(np.isfinite(dht_timestamps))
        and (dht_timestamps.size < 2 or np.all(np.diff(dht_timestamps) > 0))
    )
    print(f"   - Motor temperature: {'VALID' if thermal_ok else 'QC_FAILED'}")
    print(f"   - DHT22 values/timebase: {'VALID' if dht_values_ok and dht_timebase_ok else 'QC_FAILED'}")
    if not (all(result[0] for result in channel_qc.values()) and tb["is_valid"]
            and thermal_ok and dht_values_ok and dht_timebase_ok):
        print("   -> Window không đạt QC, dừng demo (không đưa window lỗi vào pipeline).")
        return

    # 3. Chuẩn bị packet và config đo lường rõ ràng (không bịa số). Timebase chuẩn: timestamp_us.
    t_sec = df["timestamp_us"].values / 1e6
    pulse_indices = np.where(df["hall_pulse"].values == 1)[0]
    pulse_times = t_sec[pulse_indices]

    dht_t_sec = df_dht["timestamp_us"].values / 1e6
    amb_history = [{"t": float(t), "val": float(v)} for t, v in zip(dht_t_sec, df_dht["temp_ambient"].values)]

    packet = {
        "acc_x": df["acc_x"].values,
        "acc_y": df["acc_y"].values,
        "acc_z": df["acc_z"].values,
        "vib_timestamps_sec": t_sec.tolist(),
        "fs_vib": 1000.0,
        "current": df["current"].values,
        "cur_timestamps_sec": t_sec.tolist(),
        "fs_cur": 1000.0,
        "pulse_timestamps_sec": pulse_times.tolist(),
        "temp_motor": df["temp_motor"].values.tolist(),
        "temp_motor_timestamps_sec": t_sec.tolist(),
        "temp_ambient_history": amb_history,
        # DHT22: chỉ các lần đọc thật (0.5 Hz) cùng timestamp riêng của từng lần đọc
        "ambient_temp_samples": df_dht["temp_ambient"].values.tolist(),
        "ambient_humidity_samples": df_dht["humidity_ambient"].values.tolist(),
        "ambient_timestamps_sec": dht_t_sec.tolist(),
    }

    config = {
        "pulses_per_revolution": 1,                      # DEMO-ONLY
        "ttl_sec": 3.0,                                  # DEMO-ONLY (shared contract PENDING, no Decision ID assigned)
        "sync_tolerance_us": 1000.0,                     # DEMO-ONLY (D05 / shared timebase PENDING)
        "bands_config": {"low": (0, 100), "mid": (100, 300), "high": (300, None)},  # DEMO-ONLY (spectral bands pending cross-team review)
        "harmonic_tol_hz": 2.0,                          # DEMO-ONLY
        "current_search_band_hz": (5.0, 100.0),           # DEMO-ONLY
        "spectral_search_band_hz": (5.0, 450.0),         # DEMO-ONLY (PENDING MS2/ME1)
    }

    # 4. Chạy trích xuất 50 features
    features, validity_mask, metadata = extract_all_50_features(packet, config)

    print(f"\n3. Kết quả trích xuất 50 Features:")
    print(f"   - Tổng số features : {metadata['total_features']}")
    print(f"   - Số features hợp lệ: {metadata['valid_features_count']} ({metadata['validity_percentage']:.1f}%)")
    print(f"   - Schema Version   : {metadata['schema_version']}")

    print("\n4. Bảng một số đặc trưng tiêu biểu theo PROPOSED CONTRACT:")
    print(f"   {'ID':<5} | {'Tên Feature Đề Xuất':<30} | {'Giá trị':<12} | {'Trạng thái'}")
    print("   " + "-" * 67)
    sample_fids = [
        ("F01", "RMS Acceleration X (m/s^2)"),
        ("F04", "Dynamic Vector RMS (m/s^2)"),
        ("F08", "Vector Peak (m/s^2)"),
        ("F14", "Pearson Kurtosis Y"),
        ("F16", "Dominant Freq (Hz)"),
        ("F17", "Dominant Peak Amp (m/s^2)"),
        ("F20", "Low-band Energy ((m/s^2)^2)"),
        ("F25", "Mean Current (A)"),
        ("F26", "Total RMS Current (A)"),
        ("F27", "Ripple RMS Current (A)"),
        ("F33", "Dominant Ripple Frequency (Hz)"),
        ("F35", "Time-weighted Mean RPM"),
        ("F36", "Time-weighted Median RPM"),
        ("F37", "Population Std RPM"),
        ("F40", "Coefficient of Variation"),
        ("F41", "Median Motor Temp (°C)"),
        ("F43", "Heating Slope (°C/min)"),
        ("F45", "Median Ambient Temp (°C)"),
        ("F47", "Ambient Temp Slope (°C/min)"),
        ("F49", "Median Causal Delta T (°C)"),
        ("F50", "Coherence at 1X (Welch)"),
    ]
    for fid, name in sample_fids:
        val = features.get(fid)
        st = features.get(f"{fid}_STATUS", "UNKNOWN")
        val_str = f"{val:.4f}" if isinstance(val, (int, float)) else str(val)
        print(f"   {fid:<5} | {name:<30} | {val_str:<12} | {st}")

    print("=" * 80)


if __name__ == "__main__":
    healthy_file = os.path.join(os.path.dirname(__file__), "..", "..", "tmp", "it2_week04", "synthetic_healthy_motor.csv")
    run_demo(healthy_file)
