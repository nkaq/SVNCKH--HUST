"""
Module: ml/baselines/healthy_baseline.py
Mục đích: Mô hình Baseline động cơ khỏe phân bố theo dải tốc độ quay (RPM-Conditioned Prototype).
Ghi chú khoa học:
  - Scope hiện tại: RPM-conditioned engineering baseline prototype.
  - Phân bố đầy đủ theo đa biến (motor_id, RPM, load, ambient) sẽ được mở rộng khi có dữ liệu vật lý hoàn chỉnh từ nhóm EE2.
"""

import numpy as np

from ..features._numeric import finite_scalar, rescale_finite

_FEATURE_IDS = {f"F{index:02d}" for index in range(1, 51)}


def _finite_number(value):
    return finite_scalar(value) is not None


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
        if not (np.isfinite(start) and np.isfinite(end)):
            return None
        if self.rpm_bin_width.is_integer():
            return f"RPM_{int(start)}_{int(end)}"
        return (start, end)

    def fit(self, healthy_samples):
        """Fit population mean/std from finite, usable features in each RPM bin."""
        if healthy_samples is None or isinstance(healthy_samples, (str, bytes, dict)):
            raise ValueError("healthy_samples must be a non-empty iterable of training-row dictionaries")
        try:
            samples = list(healthy_samples)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                "healthy_samples must be a non-empty iterable of training-row dictionaries"
            ) from exc
        if not samples:
            raise ValueError("healthy_samples must contain at least one training row")
        for index, sample in enumerate(samples):
            if not isinstance(sample, dict):
                raise ValueError(f"healthy_samples[{index}] must be a dictionary")
            if "rpm" not in sample or "features" not in sample:
                raise ValueError(f"healthy_samples[{index}] must contain 'rpm' and 'features'")
            if not isinstance(sample["features"], dict):
                raise ValueError(f"healthy_samples[{index}]['features'] must be a dictionary")

        binned_data = {}
        for sample in samples:
            rpm_bin = self._get_rpm_bin(sample.get("rpm"))
            if rpm_bin is None:
                continue
            features = sample.get("features", {})
            for fid, value in features.items():
                if (
                    fid in _FEATURE_IDS
                    and _finite_number(value)
                    and features.get(f"{fid}_STATUS", "VALID") == "VALID"
                ):
                    binned_data.setdefault(rpm_bin, {}).setdefault(fid, []).append(value)

        distributions = {}
        for rpm_bin, features in binned_data.items():
            stats = {"mean": {}, "std": {}, "count": 0, "feature_counts": {}}
            for fid, values in features.items():
                if len(values) < 2:
                    continue
                scale = max(abs(float(value)) for value in values)
                if scale == 0:
                    continue
                normalized = np.asarray(values, dtype=float) / scale
                mean_normalized = float(np.mean(normalized))
                std_normalized = float(np.sqrt(np.mean((normalized - mean_normalized) ** 2)))
                mean = rescale_finite(mean_normalized, scale)
                std = rescale_finite(std_normalized, scale)
                if mean is None or std is None or std <= 0:
                    continue
                stats["mean"][fid] = mean
                stats["std"][fid] = std
                stats["feature_counts"][fid] = len(values)
                stats["count"] = max(stats["count"], len(values))
            if stats["feature_counts"]:
                distributions[rpm_bin] = stats
        if not distributions:
            raise ValueError("healthy_samples contain no usable feature observations for a baseline")
        self.distributions = distributions
        return self

    def score_anomaly(self, sample_features, rpm, threshold_z):
        """Return an anomaly decision or a status when no finite score exists."""
        if not _finite_number(threshold_z) or threshold_z <= 0:
            raise ValueError("threshold_z must be finite and positive")
        if not isinstance(sample_features, dict):
            return None, "INVALID_FEATURES", {}
        rpm_bin = self._get_rpm_bin(rpm)
        if rpm_bin is None:
            return None, "INVALID_RPM", {}
        if rpm_bin not in self.distributions:
            return None, "RPM_BIN_NOT_SEEN_IN_TRAINING", {}

        stats = self.distributions[rpm_bin]
        z_scores = []
        anomalies = {}
        for fid, value in sample_features.items():
            if fid not in stats["mean"] or fid not in _FEATURE_IDS:
                continue
            if not _finite_number(value):
                continue
            if sample_features.get(f"{fid}_STATUS", "VALID") != "VALID":
                continue
            mean, std = stats["mean"][fid], stats["std"][fid]
            scale = max(abs(float(value)), abs(mean), std)
            if scale == 0:
                continue
            numerator = abs(float(value) / scale - mean / scale)
            denominator = std / scale
            if not np.isfinite(numerator) or not np.isfinite(denominator) or denominator <= 0:
                return None, "NUMERICAL_FAILURE", {}
            with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
                z = numerator / denominator
            if not np.isfinite(z):
                return None, "NUMERICAL_FAILURE", {}
            z_scores.append(z)
            if z >= threshold_z:
                anomalies[fid] = {"val": value, "mean": mean, "std": std, "z_score": z}

        if not z_scores:
            return None, "NO_SCORABLE_FEATURES", {}
        return bool(anomalies), max(z_scores), anomalies
