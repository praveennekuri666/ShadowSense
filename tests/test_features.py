"""Feature extraction, including the regression that made the whole project
look broken: a movement measure that only ever saw noise.
"""

from __future__ import annotations

import numpy as np
import pytest

import config
from software.features import FEATURE_NAMES, Window, extract, to_vector

RATE = 100.0
NSUBS = 16
N = 200  # 2 s at 100 Hz


def _window(signal_amplitude: float, freq: float = 1.4) -> Window:
    t = np.arange(N) / RATE
    base = 1.0 + signal_amplitude * np.sin(2 * np.pi * freq * t)[:, None]
    amps = (base + 1e-4 * np.random.default_rng(0).standard_normal((N, NSUBS))).astype(np.float32)
    return Window(ts=t[-1], amps=amps, rssi=np.full(N, -45.0, dtype=np.float32), duration=N / RATE)


def test_movement_follows_the_signal_not_the_noise_floor():
    still = extract(_window(0.0))
    moving = extract(_window(0.30))
    assert moving["motion"] > 5 * still["motion"], (
        "motion did not separate a still room from movement; "
        "per-subcarrier phases may be cancelling again"
    )
    assert moving["motion"] > 0.01


def test_sample_rate_is_inferred_from_the_window():
    features = extract(_window(0.1))
    assert features["fs"] == RATE
    assert features["n_samples"] == N


def test_spectral_features_are_bounded_and_find_the_peak():
    features = extract(_window(0.3, freq=2.0))
    # welch bins are coarse at 2 s, so accept the nearest bin rather than exact.
    assert 1.5 <= features["peak_hz"] <= 2.6
    assert 0.0 <= features["band_ratio"] <= 1.0
    assert 0.0 <= features["entropy"] <= 1.0


def test_feature_vector_matches_the_declared_contract():
    features = extract(_window(0.1))
    vector = to_vector(features)
    assert vector.shape == (len(FEATURE_NAMES),)
    assert np.all(np.isfinite(vector)), "a NaN feature would poison training"


def test_short_window_does_not_crash():
    tiny = Window(ts=0.0, amps=np.ones((4, NSUBS), dtype=np.float32), rssi=np.zeros(4), duration=0.04)
    features = extract(tiny)
    assert np.all(np.isfinite(to_vector(features)))


def test_band_limits_respect_nyquist():
    # A window sampled at 12 Hz cannot hold a 10 Hz upper band.
    slow = Window(
        ts=0.0,
        amps=np.random.default_rng(1).normal(1, 0.05, (24, NSUBS)).astype(np.float32),
        rssi=np.zeros(24),
        duration=2.0,
    )
    features = extract(slow)
    assert np.all(np.isfinite(to_vector(features)))
    assert features["fs"] == pytest.approx(12.0)


def test_config_values_are_sane():
    assert config.WINDOW_SEC > config.WINDOW_STRIDE_SEC > 0
    assert config.MIN_WINDOW_SAMPLES < config.WINDOW_SEC * config.CSI_RATE_HZ
    assert config.CSI_PROB_HIGH > config.CSI_PROB_LOW
    assert config.BAND_LOW_HZ < config.BAND_HIGH_HZ
