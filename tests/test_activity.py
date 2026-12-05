"""Activity classification, including the part it refuses to do.

The PRD asks for six activities plus an empty room. One CSI link can show walking, bending and
falling; it cannot show posture without a trained model. These tests pin that
distinction so a later "improvement" cannot quietly start guessing.
"""

from __future__ import annotations

import numpy as np
import pytest

import config
from software.activity import (
    ACTIVITIES,
    UNKNOWN,
    ActivityModel,
    HeuristicActivity,
    build_activity_classifier,
)
from software.features import FEATURE_NAMES


def _features(**overrides: float) -> dict[str, float]:
    base = {name: 0.0 for name in FEATURE_NAMES}
    base.update(motion=0.01, motion_std=0.001, peak_hz=0.5, band_ratio=0.2)
    base.update(overrides)
    return base


def test_the_labels_are_the_ones_the_prd_names():
    assert ACTIVITIES == (
        "walking",
        "sitting",
        "standing",
        "lying",
        "bending",
        "falling",
        "empty",
    )


def test_a_still_room_does_not_claim_a_posture():
    # Saying "lying" from a still room would be a fabrication, and the PRD
    # explicitly forbids treating lying as a fall.
    activity = HeuristicActivity().classify(_features(), motion_rel=0.4, csi_prob=0.0)
    assert activity.label == UNKNOWN
    assert activity.confidence == 0.0
    assert not activity.known


def test_walking_is_recognised_by_sustained_periodic_motion():
    activity = HeuristicActivity().classify(
        _features(peak_hz=2.0, band_ratio=0.7), motion_rel=4.0, csi_prob=0.05
    )
    assert activity.label == "walking"
    assert activity.confidence > 0.5


def test_bending_is_a_low_confidence_excursion():
    activity = HeuristicActivity().classify(
        _features(peak_hz=1.2), motion_rel=2.0, csi_prob=0.1
    )
    assert activity.label == "bending"
    # Sitting down looks the same; do not sound certain.
    assert 0.4 <= activity.confidence <= 0.8


def test_falling_needs_the_fall_score_and_stillness():
    still = HeuristicActivity().classify(
        _features(peak_hz=0.5), motion_rel=0.8, csi_prob=0.9
    )
    assert still.label == "falling"
    assert still.confidence == pytest.approx(0.9)

    # The same fall score while still moving hard is an impact, not a fall.
    moving = HeuristicActivity().classify(
        _features(peak_hz=2.0), motion_rel=6.0, csi_prob=0.9
    )
    assert moving.label != "falling"


def test_a_missing_model_falls_back_to_the_heuristic(tmp_path):
    classifier = build_activity_classifier(tmp_path / "nope.joblib")
    assert classifier.kind == "heuristic"


class _TrainedActivityModel:
    """Tiny multiclass model so the loader path is exercised for real."""

    @staticmethod
    def build(path):
        import joblib
        from sklearn.ensemble import RandomForestClassifier

        rng = np.random.default_rng(0)
        rows, labels = [], []
        for index, label in enumerate(("walking", "sitting", "standing")):
            for _ in range(30):
                row = np.zeros(len(FEATURE_NAMES))
                row[FEATURE_NAMES.index("amp_std")] = 0.1 + index
                row[FEATURE_NAMES.index("motion")] = 0.01 * (index + 1)
                rows.append(row + 0.001 * rng.standard_normal(len(FEATURE_NAMES)))
                labels.append(label)
        model = RandomForestClassifier(n_estimators=20, random_state=0).fit(rows, labels)
        joblib.dump({"model": model, "feature_names": FEATURE_NAMES}, path)
        return path


def test_a_trained_model_can_return_a_posture(tmp_path):
    path = _TrainedActivityModel.build(tmp_path / "activity.joblib")
    classifier = ActivityModel(path)
    features = _features(amp_std=1.1, motion=0.03)
    activity = classifier.classify(features, motion_rel=0.5, csi_prob=0.0)
    assert activity.kind == "model"
    assert activity.label in {"walking", "sitting", "standing"}
    assert activity.confidence > 0.5


def test_a_model_below_the_confidence_floor_reports_unknown(tmp_path, monkeypatch):
    path = _TrainedActivityModel.build(tmp_path / "activity.joblib")
    monkeypatch.setattr(config, "ACTIVITY_MIN_CONF", 1.01)
    activity = ActivityModel(path).classify(_features(), motion_rel=0.5, csi_prob=0.0)
    assert activity.label == UNKNOWN
    assert activity.confidence > 0


def test_a_broken_model_file_does_not_break_the_app(tmp_path):
    path = tmp_path / "activity.joblib"
    path.write_bytes(b"not a model")
    assert build_activity_classifier(path).kind == "heuristic"
