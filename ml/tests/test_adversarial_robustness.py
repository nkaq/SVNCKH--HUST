import numpy as np
import pytest

from ml.baselines.healthy_baseline import HealthyBaselineModel
from ml.features.fusion import compute_f49_median_causal_thermal_delta
from ml.features.pipeline import extract_all_50_features
from ml.features.thermal import compute_motor_thermal_features
from ml.features.vibration_time import compute_axis_crest, compute_axis_kurtosis, compute_axis_rms
from ml.features.current import extract_current_features
from ml.features.fusion import compute_f50_synchronized_coherence_1x
from ml.features.rpm import extract_rpm_features
from ml.features.thermal import compute_ambient_features
from ml.features.vibration_spectral import extract_vibration_spectral_features


def _assert_feature_invariants(features, mask):
    expected_ids = {f"F{index:02d}" for index in range(1, 51)}
    assert {key for key in features if len(key) == 3} == expected_ids
    assert {key for key in features if key.endswith("_STATUS")} == {
        f"{fid}_STATUS" for fid in expected_ids
    }
    assert set(mask) == expected_ids

    for fid in expected_ids:
        value = features[fid]
        status = features[f"{fid}_STATUS"]
        if status == "VALID":
            assert isinstance(value, (int, float, np.integer, np.floating))
            assert not isinstance(value, (bool, np.bool_))
            assert np.isfinite(value)
            assert mask[fid] == 1
        else:
            assert value is None
            assert mask[fid] == 0


def test_pipeline_values_statuses_and_masks_stay_consistent_for_extreme_finite_inputs():
    signal = np.tile([1e200, -1e200], 128)
    packet = {
        "acc_x": signal,
        "acc_y": signal,
        "acc_z": signal,
        "current": signal,
    }

    features, mask, metadata = extract_all_50_features(packet)

    _assert_feature_invariants(features, mask)
    assert metadata["total_features"] == 50
    assert metadata["valid_features_count"] == sum(mask.values())


def test_vibration_kurtosis_extreme_finite_signal_is_stable_and_finite():
    signal = np.tile([1e100, -1e100], 32)

    value, status = compute_axis_kurtosis(signal)

    assert status == "VALID"
    assert np.isfinite(value)
    assert np.isclose(value, 1.0)


def test_current_skewness_and_kurtosis_extremes_are_stable_and_finite():
    current = np.tile([1e100, -1e100], 64)

    features = extract_current_features(current)

    for fid in ("F31", "F32"):
        assert features[f"{fid}_STATUS"] == "VALID"
        assert np.isfinite(features[fid])
    assert np.isclose(features["F31"], 0.0)
    assert np.isclose(features["F32"], 1.0)


@pytest.mark.parametrize("mixed", [[True, 1.0], [1.0, np.bool_(True)]])
def test_mixed_bool_numeric_lists_are_rejected_across_feature_domains(mixed):
    vib_value, vib_status = compute_axis_rms(mixed * 64)
    current = extract_current_features(mixed * 64)
    rpm = extract_rpm_features([0.0, mixed[0], mixed[1]], pulses_per_rev=1)
    thermal = compute_motor_thermal_features(mixed)
    ambient = compute_ambient_features(mixed, [50.0, 51.0], [0.0, 1.0])
    motor_delta, motor_status = compute_f49_median_causal_thermal_delta(
        mixed, [0.0, 1.0], [{"t": 0.0, "val": 20.0}], ttl_sec=2.0
    )
    mixed_signal = mixed + [0.0] * 254
    coherence, coherence_status = compute_f50_synchronized_coherence_1x(
        mixed_signal, np.arange(256) / 64.0, np.ones(256), np.arange(256) / 64.0,
        64.0, 64.0, 60.0, sync_tolerance_us=10.0, harmonic_tol_hz=1.0
    )

    assert vib_value is None and vib_status.startswith("NOT_COMPUTABLE")
    assert current["F25"] is None and current["F25_STATUS"].startswith("NOT_COMPUTABLE")
    assert rpm["F35"] is None and rpm["F35_STATUS"].startswith("NOT_COMPUTABLE")
    assert thermal["F41"] is None and thermal["F41_STATUS"].startswith("NOT_COMPUTABLE")
    assert ambient["F45"] is None and ambient["F45_STATUS"].startswith("NOT_COMPUTABLE")
    assert motor_delta is None and motor_status.startswith("NOT_COMPUTABLE")
    assert coherence is None and coherence_status.startswith("NOT_COMPUTABLE")


@pytest.mark.parametrize(
    "peak,rms",
    [
        ("1.0", 1.0),
        ([1.0], 1.0),
        (True, 1.0),
        (np.nan, 1.0),
        (np.inf, 1.0),
        (-1.0, 1.0),
        (1.0, np.array([1.0])),
    ],
)
def test_crest_factor_rejects_non_scalar_nonfinite_or_negative_peak(peak, rms):
    value, status = compute_axis_crest(peak, rms)
    assert value is None
    assert status.startswith("NOT_COMPUTABLE")


def test_crest_factor_keeps_existing_rms_threshold_and_valid_ratio():
    assert compute_axis_crest(2.0, 1.0) == (2.0, "VALID")
    value, status = compute_axis_crest(2.0, 1e-6)
    assert value is None and status.startswith("NOT_COMPUTABLE")


@pytest.mark.parametrize("fs", [True, np.array([1000.0, 2000.0])], ids=["bool", "vector"])
def test_spectral_sampling_rate_requires_a_finite_positive_scalar(fs):
    signal = np.sin(np.arange(256))

    features = extract_vibration_spectral_features(
        signal, np.zeros_like(signal), np.zeros_like(signal), fs=fs
    )

    for index in range(16, 25):
        fid = f"F{index:02d}"
        assert features[fid] is None
        assert features[f"{fid}_STATUS"].startswith("NOT_COMPUTABLE")


def test_spectral_overflow_never_returns_valid_non_finite_features():
    signal = 1e200 * np.sin(2 * np.pi * np.arange(256) / 16)

    features = extract_vibration_spectral_features(
        signal,
        np.zeros_like(signal),
        np.zeros_like(signal),
        fs=128.0,
        spectral_search_band_hz=(1.0, 60.0),
        bands_config={"low": (0.0, 20.0), "mid": (20.0, 40.0), "high": (40.0, None)},
    )

    for index in range(16, 25):
        fid = f"F{index:02d}"
        if features[f"{fid}_STATUS"] == "VALID":
            assert np.isfinite(features[fid])
        else:
            assert features[fid] is None


def test_thermal_slope_is_invariant_to_large_timestamp_origin():
    temperatures = [40.0, 41.0, 42.0]
    reference = compute_motor_thermal_features(temperatures, [0.0, 60.0, 120.0])
    shifted = compute_motor_thermal_features(
        temperatures, [1e12, 1e12 + 60.0, 1e12 + 120.0]
    )

    assert reference["F43_STATUS"] == shifted["F43_STATUS"] == "VALID"
    assert np.isclose(reference["F43"], shifted["F43"], rtol=1e-10)


def test_f49_rejects_temperatures_outside_thermal_feature_ranges():
    motor, status = compute_f49_median_causal_thermal_delta(
        [1000.0], [1.0], [{"t": 0.0, "val": 25.0}], ttl_sec=2.0
    )
    assert motor is None and status.startswith("NOT_COMPUTABLE")

    ambient, status = compute_f49_median_causal_thermal_delta(
        [40.0], [1.0], [{"t": 0.0, "val": -100.0}], ttl_sec=2.0
    )
    assert ambient is None and status.startswith("NOT_COMPUTABLE")


def test_f50_coherence_is_scale_invariant_for_extreme_finite_signals():
    fs = 64.0
    timestamps = np.arange(512) / fs
    base = np.sin(2 * np.pi * 8 * timestamps)
    coherence, status = compute_f50_synchronized_coherence_1x(
        1e200 * base,
        timestamps,
        2e200 * base,
        timestamps,
        fs,
        fs,
        rpm=480.0,
        sync_tolerance_us=10.0,
        harmonic_tol_hz=1.0,
    )

    assert status == "VALID"
    assert np.isfinite(coherence)
    assert 0.0 <= coherence <= 1.0

    offset_coherence, offset_status = compute_f50_synchronized_coherence_1x(
        1e8 + base,
        timestamps,
        -1e8 + 2.0 * base,
        timestamps,
        fs,
        fs,
        rpm=480.0,
        sync_tolerance_us=10.0,
        harmonic_tol_hz=1.0,
    )
    assert offset_status == "VALID"
    assert np.isclose(offset_coherence, coherence, rtol=1e-10)


def test_baseline_reports_numerical_failure_instead_of_skipping_overflowed_z_score():
    model = HealthyBaselineModel(rpm_bin_width=100.0).fit([
        {"rpm": 50.0, "features": {"F01": -1e-300, "F01_STATUS": "VALID"}},
        {"rpm": 50.0, "features": {"F01": 1e-300, "F01_STATUS": "VALID"}},
    ])

    decision, status, details = model.score_anomaly(
        {"F01": 1e308, "F01_STATUS": "VALID"}, rpm=50.0, threshold_z=3.0
    )

    assert decision is None
    assert status == "NUMERICAL_FAILURE"
    assert details == {}
