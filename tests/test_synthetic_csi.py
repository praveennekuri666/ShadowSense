"""The demonstration generator and its synthetic classifier.

These tests protect the boundary: the generator only produces the activity labels,
its output is finite and bounded, and the demo classifier can separate its own
patterns. None of this says anything about measured Wi-Fi CSI.
"""

from __future__ import annotations

import numpy as np
import pytest

from software.synthetic_csi import (
    ACTIVITIES,
    SEQUENCE,
    SAMPLE_RATE,
    SUBSCARRIERS,
    WINDOW_SECONDS,
    build_demo_model,
    generate_window,
    window_features,
)

N = int(WINDOW_SECONDS * SAMPLE_RATE)


@pytest.mark.parametrize("activity", ACTIVITIES)
def test_every_activity_produces_a_bounded_window(activity):
    amp = generate_window(activity, rng=np.random.default_rng(0))
    assert amp.shape == (N, SUBSCARRIERS)
    assert np.isfinite(amp).all()
    assert amp.min() >= 0.35
    assert amp.max() <= 1.8


def test_an_unknown_activity_is_rejected_rather_than_invented():
    with pytest.raises(ValueError):
        generate_window("teleporting")


def test_the_same_seed_gives_the_same_window():
    first = generate_window("walking", rng=np.random.default_rng(11))
    second = generate_window("walking", rng=np.random.default_rng(11))
    assert np.array_equal(first, second)


def test_the_automatic_sequence_contains_a_fall_and_uses_known_labels():
    assert "falling" in SEQUENCE
    assert set(SEQUENCE) <= set(ACTIVITIES)


def test_features_cover_the_activity_contract_without_nan():
    features = window_features(generate_window("falling", rng=np.random.default_rng(3)))
    assert "demo_shift" in features
    assert all(np.isfinite(value) for value in features.values())


@pytest.fixture(scope="module")
def model():
    return build_demo_model(seed=7, rows_per_activity=30)


def test_the_demo_classifier_separates_its_own_generated_patterns(model):
    # A low bar on purpose: this is a smoke test for a synthetic demo, not an
    # accuracy claim. If it cannot separate its own drawings, the demo is broken.
    assert model.accuracy >= 0.75
    assert set(model.labels) == set(ACTIVITIES)


def test_predictions_are_one_of_the_activity_labels(model):
    for activity in ACTIVITIES:
        amp = generate_window(activity, rng=np.random.default_rng(5))
        label, confidence = model.predict(amp)
        assert label in ACTIVITIES
        assert 0.0 <= confidence <= 1.0
