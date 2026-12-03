"""
Module: ml/baselines/healthy_baseline.py
Mục đích: Mô hình Baseline động cơ khỏe phân bố theo dải tốc độ quay (RPM-Conditioned Prototype).
Ghi chú khoa học:
  - Scope hiện tại: RPM-conditioned engineering baseline prototype.
  - Phân bố đầy đủ theo đa biến (motor_id, RPM, load, ambient) sẽ được mở rộng khi có dữ liệu vật lý hoàn chỉnh từ nhóm EE2.
"""

from numbers import Real

import numpy as np


def _finite_number(value):
    return isinstance(value, Real) and not isinstance(value, bool) and np.isfinite(value)


class HealthyBaselineModel:
    """Fit an RPM-conditioned engineering prototype from healthy training rows."""

    STATUS = "RPM_CONDITIONED_ENGINEERING_PROTOTYPE"

    def __init__(self, rpm_bin_width):
        if not _finite_number(rpm_bin_width) or rpm_bin_width <= 0:
            raise ValueError("rpm_bin_width must be finite and positive")
        self.rpm_bin_width = float(rpm_bin_width)
        self.distributions = {}

    def _get_rpm_bin(self, rpm):
        if not _finite_number(rpm) or rpm <= 0:
            return None
        index = rpm / self.rpm_bin_width
        if not np.isfinite(index):
            return None
        start = int(index) * self.rpm_bin_width
        end = start + self.rpm_bin_width
        if self.rpm_bin_width.is_integer():
            return f"RPM_{int(start)}_{int(end)}"
        return (start, end)

    def fit(self, healthy_samples):
        """Fit population mean/std from finite, usable features in each RPM bin."""
        binned_data = {}
        for sample in healthy_samples:
            rpm_bin = self._get_rpm_bin(sample.get("rpm"))
            if rpm_bin is None:
                continue
            features = sample.get("features", {})
            for fid, value in features.items():
                if _finite_number(value) and features.get(f"{fid}_STATUS", "VALID") == "VALID":
                    binned_data.setdefault(rpm_bin, {}).setdefault(fid, []).append(value)

        distributions = {}
        for rpm_bin, features in binned_data.items():
            stats = {"mean": {}, "std": {}, "count": 0, "feature_counts": {}}
            for fid, values in features.items():
                if len(values) < 2:
                    continue
                with np.errstate(over="ignore", invalid="ignore"):
                    mean, std = float(np.mean(values)), float(np.std(values))
                if not (np.isfinite(mean) and np.isfinite(std) and std > 0):
                    continue
                stats["mean"][fid] = mean
                stats["std"][fid] = std
                stats["feature_counts"][fid] = len(values)
                stats["count"] = max(stats["count"], len(values))
            if stats["feature_counts"]:
                distributions[rpm_bin] = stats
        self.distributions = distributions
        return self

    def score_anomaly(self, sample_features, rpm, threshold_z):
        """Return an anomaly decision or a status when no finite score exists."""
        if not _finite_number(threshold_z) or threshold_z <= 0:
            raise ValueError("threshold_z must be finite and positive")
        rpm_bin = self._get_rpm_bin(rpm)
        if rpm_bin is None:
            return None, "INVALID_RPM", {}
        if rpm_bin not in self.distributions:
            return None, "RPM_BIN_NOT_SEEN_IN_TRAINING", {}

        stats = self.distributions[rpm_bin]
        z_scores = []
        anomalies = {}
        for fid, value in sample_features.items():
            if fid not in stats["mean"] or not _finite_number(value):
                continue
            if sample_features.get(f"{fid}_STATUS", "VALID") != "VALID":
                continue
            mean, std = stats["mean"][fid], stats["std"][fid]
            z = abs(float(value) - mean) / std
            if not np.isfinite(z):
                continue
            z_scores.append(z)
            if z >= threshold_z:
                anomalies[fid] = {"val": value, "mean": mean, "std": std, "z_score": z}

        if not z_scores:
            return None, "NO_SCORABLE_FEATURES", {}
        return bool(anomalies), max(z_scores), anomalies
