"""
Module: tests/test_healthy_baseline.py
Mục đích: Kiểm thử mô hình Healthy Baseline RPM-Conditioned Prototype.
"""

import numpy as np
import pytest

from ml.baselines.healthy_baseline import HealthyBaselineModel


def test_healthy_baseline_conditioned_on_rpm():
    """Kiểm tra mô hình phân phối conditioned trên RPM với random seed cố định."""
    np.random.seed(42)
    model = HealthyBaselineModel(rpm_bin_width=200.0)

    # Giả lập dữ liệu motor khỏe ở 900 RPM (F01 ~ 0.2 m/s^2, F04 ~ 0.3 m/s^2)
    samples = []
    for _ in range(50):
        samples.append({
            "rpm": 900.0 + np.random.uniform(-30, 30),
            "features": {
                "F01": float(0.20 + 0.01 * np.random.randn()),
                "F04": float(0.30 + 0.02 * np.random.randn()),
            },
        })

    model.fit(samples)

    # 1. Mẫu bình thường (Normal sample)
    normal_sample = {"F01": 0.21, "F04": 0.31}
    is_anomaly, max_z, details = model.score_anomaly(normal_sample, rpm=910.0, threshold_z=3.0)
    assert is_anomaly is False
    assert max_z < 3.0
    assert len(details) == 0

    # 2. Mẫu lỗi rung lắc mạnh (Fault sample: F01 vọt lên 0.6 m/s^2)
    fault_sample = {"F01": 0.60, "F04": 0.31}
    is_anomaly_fault, max_z_fault, details_fault = model.score_anomaly(fault_sample, rpm=910.0, threshold_z=3.0)
    assert is_anomaly_fault is True
    assert max_z_fault > 5.0
    assert "F01" in details_fault

def test_baseline_skips_unscorable_features_and_handles_fractional_bins():
    model = HealthyBaselineModel(rpm_bin_width=100.5).fit([
        {"rpm": 100.1, "features": {"F01": 100, "F01_STATUS": "NOT_COMPUTABLE"}},
        {"rpm": 100.2, "features": {"F01": 1, "F02": 3, "F03": np.inf}},
        {"rpm": 100.4, "features": {"F01": 3, "F02": 3, "F03": 1}},
        {"rpm": np.nan, "features": {"F01": 200}},
    ])
    assert model.score_anomaly({"F01": 2}, 100.3, 3) == (False, 0.0, {})
    assert model.score_anomaly({"F01": np.inf, "F02": 9}, 100.3, 3) == (
        None, "NO_SCORABLE_FEATURES", {}
    )
    assert model.score_anomaly({"F01": 2}, 100.5, 3)[1] == "RPM_BIN_NOT_SEEN_IN_TRAINING"
    assert model.score_anomaly({"F01": 2}, np.inf, 3)[1] == "INVALID_RPM"
    with pytest.raises(ValueError, match="rpm_bin_width"):
        HealthyBaselineModel(rpm_bin_width=0)
    with pytest.raises(ValueError, match="threshold_z"):
        model.score_anomaly({"F01": 2}, 100, np.nan)
