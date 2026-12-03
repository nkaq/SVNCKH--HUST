"""
Module: ml/features/pipeline.py
Mục đích: Pipeline hợp nhất trích xuất 50 Features (F01 - F50) theo PROPOSED CONTRACT V0.2.
NGUYÊN TẮC:
  - Tuyệt đối không tự ý gán giá trị mặc định (No Fabricated Defaults).
  - So khớp tính hợp lệ bằng kiểm tra chính xác (Exact status == 'VALID').
  - Pipeline KHÔNG tự kiểm QC timebase: window có is_valid=False từ ml.preprocessing (duplicate timestamp,
    gap, reset, đổi session) không được đưa vào đây. Adapter parser -> pipeline: PENDING.
"""

from .vibration_time import extract_vibration_time_features
from .vibration_spectral import extract_vibration_spectral_features
from .current import extract_current_features
from .rpm import extract_rpm_features
from .thermal import compute_motor_thermal_features, compute_ambient_features
from .fusion import extract_fusion_features
from ._numeric import finite_scalar

SCHEMA_VERSION = "0.2.0-proposed"


def extract_all_50_features(data_packet, config=None):
    """
    Trích xuất toàn bộ 50 features F01 -> F50 từ một gói dữ liệu cửa sổ (window packet).
    Tất cả tham số đo lường và cấu hình phải được cung cấp rõ ràng qua data_packet hoặc config.
    """
    if not isinstance(data_packet, dict):
        data_packet = {}
    if not isinstance(config, dict):
        config = {}

    # Dữ liệu tín hiệu
    fs_vib = data_packet.get("fs_vib")
    fs_cur = data_packet.get("fs_cur")
    acc_x = data_packet.get("acc_x")
    acc_y = data_packet.get("acc_y")
    acc_z = data_packet.get("acc_z")
    vib_ts = data_packet.get("vib_timestamps_sec")
    current = data_packet.get("current")
    cur_ts = data_packet.get("cur_timestamps_sec")

    # Xung Hall / Encoder
    pulse_ts = data_packet.get("pulse_timestamps_sec")

    # Nhiệt độ & Môi trường
    t_motor = data_packet.get("temp_motor")
    t_motor_ts = data_packet.get("temp_motor_timestamps_sec")
    amb_hist = data_packet.get("temp_ambient_history")
    amb_t_samples = data_packet.get("ambient_temp_samples")
    amb_h_samples = data_packet.get("ambient_humidity_samples")
    amb_ts = data_packet.get("ambient_timestamps_sec")

    # Các tham số cấu hình (Không tự gán default)
    pulses_per_rev = config.get("pulses_per_revolution")
    ttl_sec = config.get("ttl_sec")
    sync_tolerance_us = config.get("sync_tolerance_us")
    bands_config = config.get("bands_config")
    harmonic_tol_hz = config.get("harmonic_tol_hz")
    spectral_search_band_hz = config.get("spectral_search_band_hz")  # PENDING: dải tìm kiếm F16/F17

    features = {}

    # 1. RPM Features (F35 - F40)
    rpm_feats = extract_rpm_features(pulse_ts, pulses_per_rev=pulses_per_rev)
    features.update(rpm_feats)
    estimated_rpm = features.get("F35")

    # 2. Vibration Time-domain (F01 - F15)
    vib_time_feats = extract_vibration_time_features(acc_x, acc_y, acc_z)
    features.update(vib_time_feats)

    # 3. Vibration Spectral (F16 - F24)
    vib_spec_feats = extract_vibration_spectral_features(
        acc_x, acc_y, acc_z, fs=fs_vib, rpm=estimated_rpm,
        bands_config=bands_config, harmonic_tol_hz=harmonic_tol_hz,
        spectral_search_band_hz=spectral_search_band_hz
    )
    features.update(vib_spec_feats)

    # 4. Current Features (F25 - F34)
    cur_feats = extract_current_features(
        current, fs=fs_cur, rpm=estimated_rpm, harmonic_tol_hz=harmonic_tol_hz,
        current_search_band_hz=config.get("current_search_band_hz")
    )
    features.update(cur_feats)

    # 5. Motor Thermal (F41 - F44)
    mot_therm_feats = compute_motor_thermal_features(t_motor, timestamps_sec=t_motor_ts)
    features.update(mot_therm_feats)

    # 6. Ambient Thermal (F45 - F48)
    amb_feats = compute_ambient_features(amb_t_samples, amb_h_samples, timestamps_sec=amb_ts)
    features.update(amb_feats)

    # 7. Fusion Features (F49 - F50)
    fusion_feats = extract_fusion_features(
        t_motor, t_motor_ts, amb_hist,
        acc_x, vib_ts, current, cur_ts,
        fs_vib, fs_cur, estimated_rpm,
        ttl_sec=ttl_sec, sync_tolerance_us=sync_tolerance_us, harmonic_tol_hz=harmonic_tol_hz
    )
    features.update(fusion_feats)

    # Validity mask: 1 nếu EXACT status == "VALID", 0 nếu khác
    validity_mask = {}
    valid_count = 0
    for i in range(1, 51):
        fid = f"F{i:02d}"
        status_key = f"{fid}_STATUS"
        st = features.get(status_key)
        if st is None:
            st = "NOT_COMPUTABLE (MISSING_STATUS)"
        if st == "VALID":
            if finite_scalar(features.get(fid)) is None:
                features[fid] = None
                st = "NOT_COMPUTABLE (NONFINITE_FEATURE_OUTPUT)"
        else:
            features[fid] = None
        features[status_key] = st
        is_ok = 1 if st == "VALID" else 0
        validity_mask[fid] = is_ok
        if is_ok:
            valid_count += 1

    metadata = {
        "schema_version": SCHEMA_VERSION,
        "total_features": 50,
        "valid_features_count": valid_count,
        "validity_percentage": (valid_count / 50.0) * 100.0,
    }

    return features, validity_mask, metadata
