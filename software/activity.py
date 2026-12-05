"""Activity classification: the PRD's activity labels, two implementations.

The PRD names walking, sitting, standing, lying, bending and falling, plus an
empty room. That is a **seven-class** problem, and one Wi-Fi link cannot honestly
separate the static postures on its own: sitting, standing, lying and empty
differ by posture, and a 2 s amplitude/Doppler window does not carry posture
without training on that room.

So there are two classifiers with one interface:

* `ActivityModel` - a multiclass model trained by `software/train.py --task
  activity` on real, labelled windows. This is the only way to get all seven
  labels, and the only one whose output belongs in a report.
* `HeuristicActivity` - a transparent placeholder for bring-up. It reports
  **walking**, **bending** and **falling**, which CSI can actually show, and
  says **unknown** for static posture or an empty room instead of guessing
  between sitting, standing, lying and empty.

That asymmetry is deliberate. A dashboard that confidently says "lying" from a
still room is worse than one that says "still, posture unknown".
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

import config

# The six PRD activities plus an empty room.
ACTIVITIES: tuple[str, ...] = (
    "walking",
    "sitting",
    "standing",
    "lying",
    "bending",
    "falling",
    "empty",
)
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Activity:
    label: str
    confidence: float
    kind: str  # "heuristic" | "model"

    @property
    def known(self) -> bool:
        return self.label in ACTIVITIES


def _clip01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


class HeuristicActivity:
    """Rule-based placeholder. Only claims what one CSI link can show."""

    kind = "heuristic"

    def classify(
        self, features: dict[str, float], motion_rel: float, csi_prob: float
    ) -> Activity:
        # A fall candidate is a motion spike followed by stillness; the detector
        # already encodes the spike, so stillness is the discriminator here.
        if csi_prob >= config.CSI_PROB_HIGH and motion_rel <= config.IMMOBILE_RATIO:
            return Activity("falling", _clip01(csi_prob), self.kind)

        # Walking is sustained, periodic whole-body motion.
        peak_hz = float(features.get("peak_hz", 0.0))
        if motion_rel >= config.ACTIVITY_WALK_RATIO and 0.8 <= peak_hz <= 3.5:
            confidence = min(0.90, 0.55 + 0.10 * (motion_rel - config.ACTIVITY_WALK_RATIO))
            return Activity("walking", _clip01(confidence), self.kind)

        # Bending is a shorter, less periodic excursion. It is also what sitting
        # down looks like, so the confidence stays low.
        if motion_rel >= config.ACTIVITY_BEND_RATIO:
            confidence = min(0.75, 0.45 + 0.10 * (motion_rel - config.ACTIVITY_BEND_RATIO))
            return Activity("bending", _clip01(confidence), self.kind)

        # Still room: posture is not observable, so do not invent one.
        return Activity(UNKNOWN, 0.0, self.kind)


class ActivityModel:
    """Multiclass classifier loaded from `software/train.py --task activity`."""

    kind = "model"

    def __init__(self, model_path: Path) -> None:
        import joblib

        from software.features import FEATURE_NAMES

        bundle = joblib.load(model_path)
        self.model = bundle["model"]
        self.feature_names: list[str] = bundle.get("feature_names", FEATURE_NAMES)
        self.classes: list[str] = [str(c) for c in getattr(self.model, "classes_", [])]
        self.trained_on: str = bundle.get("trained_on", "unknown")

    def classify(
        self, features: dict[str, float], motion_rel: float, csi_prob: float
    ) -> Activity:
        vector = np.array([[features[n] for n in self.feature_names]], dtype=np.float64)
        proba = self.model.predict_proba(vector)[0]
        best = int(np.argmax(proba))
        label = self.classes[best] if best < len(self.classes) else UNKNOWN
        confidence = float(proba[best])
        if confidence < config.ACTIVITY_MIN_CONF:
            return Activity(UNKNOWN, confidence, self.kind)
        return Activity(label, confidence, self.kind)


def build_activity_classifier(model_path: Path | None = None):
    path = model_path or config.ACTIVITY_MODEL_PATH
    if Path(path).exists():
        try:
            return ActivityModel(Path(path))
        except Exception:  # noqa: BLE001 - a broken model must not stop the app
            return HeuristicActivity()
    return HeuristicActivity()


__all__ = [
    "ACTIVITIES",
    "UNKNOWN",
    "Activity",
    "ActivityModel",
    "HeuristicActivity",
    "build_activity_classifier",
]
