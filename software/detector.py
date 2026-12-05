"""CSI fall probability.

Two implementations, one interface:

* `HeuristicDetector` - a transparent rule, no labels needed. This is what
  runs until you have recorded data. It fires on the signature the plan calls
  a fall candidate: a motion spike well above the room baseline, followed by a
  collapse to stillness.
* `ModelDetector` - a scikit-learn classifier loaded from disk once
  `software/train.py` has produced one from labelled CSV data.

The heuristic is a placeholder, not a result. Say so in the report.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

import config
from software.features import FEATURE_NAMES, to_vector


def _clip01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


class HeuristicDetector:
    kind = "heuristic"

    def probability(self, features: dict[str, float], motions: np.ndarray) -> float:
        """`motions` is the recent motion history, oldest first."""
        if motions.size < 6:
            return 0.0

        skipped = motions[: -config.BASELINE_SKIP] if motions.size > config.BASELINE_SKIP else motions
        baseline_window = skipped[-config.BASELINE_WINDOW :]
        baseline = float(np.median(baseline_window)) if baseline_window.size >= 5 else 0.0
        baseline = max(baseline, 1e-9)

        peak = float(np.max(motions[-6:]))  # ~3 s at 0.5 s stride
        current = float(motions[-1])

        spike = peak / baseline
        # A fall is a spike followed by stillness. A graceful sit-down also
        # decays, so the drop only counts once the room is quiet again.
        still = current <= 2.0 * baseline
        drop = (1.0 - (current / peak)) if (still and peak > 0) else 0.0

        spike_term = _clip01(
            (spike - config.FALL_SPIKE_RATIO) / (2.0 * config.FALL_SPIKE_RATIO)
        )
        return _clip01(0.35 * spike_term + 0.65 * _clip01(drop))


class ModelDetector:
    kind = "model"

    def __init__(self, model_path: Path) -> None:
        import joblib

        bundle = joblib.load(model_path)
        self.model = bundle["model"]
        self.feature_names: list[str] = bundle.get("feature_names", FEATURE_NAMES)
        self.trained_on: str = bundle.get("trained_on", "unknown")

    def probability(self, features: dict[str, float], motions: np.ndarray) -> float:
        vector = np.array([[features[n] for n in self.feature_names]], dtype=np.float64)
        proba = self.model.predict_proba(vector)[0]
        classes = list(self.model.classes_)
        return float(proba[classes.index(1)]) if 1 in classes else 0.0


def build_detector(model_path: Path | None = None):
    path = model_path or config.MODEL_PATH
    if Path(path).exists():
        try:
            return ModelDetector(Path(path))
        except Exception:  # noqa: BLE001 - a broken model must not stop the app
            return HeuristicDetector()
    return HeuristicDetector()


__all__ = [
    "HeuristicDetector",
    "ModelDetector",
    "build_detector",
    "to_vector",
]
