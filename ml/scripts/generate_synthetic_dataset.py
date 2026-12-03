"""
Script: scripts/generate_synthetic_dataset.py
Mục đích: Tạo tập dữ liệu mô phỏng (Synthetic Dataset) cho pipeline PC-side (V0.2-PROPOSED):
  - Timebase: sample_index uint32 và timestamp_us (số nguyên µs, làm tròn đúng lưới 1/fs).
    Đây là DỮ LIỆU MÔ PHỎNG, không phải đầu ra của firmware EE2; schema EE2 -> IT2: PENDING.
  - Cảm biến: Rung ADXL345 (m/s^2), Dòng ACS724 (A), PT100 (°C), xung Hall.
  - DHT22 là cảm biến chậm 0.5 Hz: lưu SỰ KIỆN đọc riêng (file *_dht22_events.csv, mỗi dòng một lần đọc
    kèm timestamp_us), KHÔNG lưu thành mảng dài N ở 1 kHz để tránh hiểu nhầm DHT22 được lấy mẫu 1 kHz.

Cột `timestamp_ms_derived` là trường DẪN XUẤT/LEGACY (= timestamp_us / 1000) chỉ để tiện xem bằng mắt;
nguồn chuẩn của timebase là `timestamp_us`. Code PC-side không được dùng timestamp_ms_derived làm đầu vào.
"""

import os
import numpy as np
import pandas as pd

DHT22_PERIOD_SEC = 2.0  # 0.5 Hz


def generate_synthetic_motor_run(duration_sec=10.0, fs=1000.0, rpm=900.0, is_fault=False):
    """
    Tạo dữ liệu đa cảm biến của một lượt chạy (run).
    Trả về (df_main, df_dht22_events).
    duration_sec mặc định 10 s để có >= 2 lần đọc DHT22 (0.5 Hz) -> tính được độ dốc F47/F48.
    """
    N = int(duration_sec * fs)
    t = np.arange(N) / fs
    # Làm tròn (không cắt cụt) để lưới timestamp đều đúng 1e6/fs µs
    ts_us = np.rint(np.arange(N) * (1e6 / fs)).astype(np.int64)
    sample_indices = np.arange(N, dtype=np.uint32)

    # 1. Tín hiệu rung động ADXL345 (m/s^2): 1g = 9.80665 m/s^2
    G = 9.80665
    rot_freq = rpm / 60.0  # 900 RPM = 15 Hz
    noise_level = 0.05 * G
    vib_fault_amp = 0.4 * G if is_fault else 0.05 * G

    acc_x = 0.2 * G * np.sin(2 * np.pi * rot_freq * t) + vib_fault_amp * np.sin(2 * np.pi * 2 * rot_freq * t) + np.random.normal(0, noise_level, N)
    acc_y = 0.15 * G * np.cos(2 * np.pi * rot_freq * t) + np.random.normal(0, noise_level, N)
    acc_z = 1.0 * G + 0.1 * G * np.sin(2 * np.pi * rot_freq * t) + np.random.normal(0, noise_level, N)

    # 2. Dòng điện ACS724 (A)
    grid_freq = 50.0
    base_current = 2.5
    current = base_current * np.sin(2 * np.pi * grid_freq * t) + 0.15 * np.sin(2 * np.pi * rot_freq * t) + np.random.normal(0, 0.02, N)

    # 3. Nhiệt độ động cơ (PT100 + MAX31865), biểu diễn tại lưới 1 kHz của file (mô phỏng, nội suy)
    temp_motor = 45.0 + (0.5 / 60.0) * t + np.random.normal(0, 0.02, N)

    # 4. Xung Hall (1 xung / vòng quay)
    pulse_interval_sec = 60.0 / rpm
    pulse_indices = np.where(np.diff(np.floor(t / pulse_interval_sec)) > 0)[0]
    hall_pulse = np.zeros(N, dtype=int)
    hall_pulse[pulse_indices] = 1

    df_main = pd.DataFrame({
        "sample_index": sample_indices,
        "timestamp_us": ts_us,
        "timestamp_ms_derived": ts_us / 1000.0,  # legacy/derived, KHÔNG phải nguồn chuẩn
        "acc_x": acc_x,
        "acc_y": acc_y,
        "acc_z": acc_z,
        "current": current,
        "hall_pulse": hall_pulse,
        "temp_motor": temp_motor,
    })

    # 5. DHT22 môi trường: sự kiện đọc mỗi 2.0 s (0.5 Hz) tại t = 0, 2, 4, ... < duration.
    #    Giá trị hằng số (synthetic); mỗi dòng là một lần đọc thật với timestamp riêng.
    n_events = int(np.floor((duration_sec - 1e-9) / DHT22_PERIOD_SEC)) + 1
    dht_ts_us = np.rint(np.arange(n_events) * DHT22_PERIOD_SEC * 1e6).astype(np.int64)
    df_dht22 = pd.DataFrame({
        "timestamp_us": dht_ts_us,
        "temp_ambient": np.full(n_events, 26.0),
        "humidity_ambient": np.full(n_events, 62.0),
    })

    return df_main, df_dht22


def _write_run(out_dir, name, **kwargs):
    df_main, df_dht = generate_synthetic_motor_run(**kwargs)
    main_path = os.path.join(out_dir, f"{name}.csv")
    dht_path = os.path.join(out_dir, f"{name}_dht22_events.csv")
    df_main.to_csv(main_path, index=False)
    df_dht.to_csv(dht_path, index=False)
    print(f" -> {main_path} ({len(df_main)} mẫu) + {dht_path} ({len(df_dht)} lần đọc DHT22)")


if __name__ == "__main__":
    out_dir = os.path.join(os.path.dirname(__file__), "..", "..", "tmp", "it2_week04")
    os.makedirs(out_dir, exist_ok=True)

    print(">>> Đang sinh dữ liệu mô phỏng (Synthetic Datasets V0.2-PROPOSED)...")
    np.random.seed(42)
    _write_run(out_dir, "synthetic_healthy_motor", duration_sec=10.0, rpm=900.0, is_fault=False)
    _write_run(out_dir, "synthetic_fault_motor", duration_sec=10.0, rpm=900.0, is_fault=True)
    print(">>> HOÀN THÀNH TẠO DỮ LIỆU MÔ PHỎNG V0.2-PROPOSED!")
