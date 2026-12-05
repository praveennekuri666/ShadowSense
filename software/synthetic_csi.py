"""Synthetic CSI for the demonstration dashboard.

This module exists for the simulator screen only. It generates artificial
CSI-like amplitude patterns, trains a demo classifier on them, and reports a
holdout score that describes **only these generated patterns**.

It is deliberately separate from `software/sources.py` (which talks to real
boards) and from `software/train.py` (which refuses synthetic rows by default).
Nothing here is a measurement, and nothing here may be reported as one.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from software import features
from software.features import FEATURE_NAMES, Window

SUBSCARRIERS = 32
SAMPLE_RATE = 100.0

# The activity classes the PRD names: six activities plus an empty room.
ACTIVITIES: tuple[str, ...] = (
    "walking",
    "sitting",
    "standing",
    "lying",
    "bending",
    "falling",
    "empty",
)

# One loop of the automatic demo. A fall appears once per cycle, followed by a
# standing window so the alert can be seen alongside normal output.
SEQUENCE: tuple[str, ...] = (
    "empty",
    "walking",
    "walking",
    "standing",
    "sitting",
    "bending",
    "lying",
    "walking",
    "falling",
    "standing",
    "empty",
)

WINDOW_SECONDS = 5.0

# Extra demo-only features. They are computed from the generated waveform and
# exist to separate the shapes this simulator draws; they are not proposed as
# real CSI features.
DEMO_FEATURE_NAMES: tuple[str, ...] = (
    "demo_peak_slope",
    "demo_fast_std",
    "demo_slow_std",
    "demo_quiet_frac",
    "demo_recovery",
    "demo_breath_power",
    "demo_drift_power",
    "demo_shift",
)
DEMO_VECTOR_NAMES: tuple[str, ...] = tuple(FEATURE_NAMES) + DEMO_FEATURE_NAMES


def _gaussian(tt: np.ndarray, centre: float, width: float) -> np.ndarray:
    return np.exp(-0.5 * ((tt - centre) / width) ** 2)


def generate_window(
    activity: str,
    *,
    noise: float = 0.04,
    room_factor: float = 1.0,
    movement: float = 1.5,
    seconds: float = WINDOW_SECONDS,
    fs: float = SAMPLE_RATE,
    t0: float = 0.0,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """Return a (samples x subcarriers) synthetic amplitude window.

    The shapes are chosen to be *separable for the demo classifier*, not to
    reproduce any measured channel. `noise`, `room_factor` and `movement`
    match the three sidebar sliders.
    """
    if activity not in ACTIVITIES:
        raise ValueError(f"unknown activity: {activity}")

    generator = np.random.default_rng() if rng is None else rng
    count = max(8, int(round(seconds * fs)))
    tt = t0 + np.arange(count, dtype=np.float64) / fs
    sub = np.arange(SUBSCARRIERS, dtype=np.float64)[:, None]
    phase = 0.42 * sub

    # Static per-subcarrier profile plus a room-dependent ripple. The profile
    # is what makes the heatmap look like banded subcarriers rather than noise.
    amp = 1.0 + 0.050 * np.sin(0.9 * sub + 0.3) + 0.020 * np.sin(2.1 * sub)
    amp = amp + (room_factor - 1.0) * 0.045 * np.sin(
        2 * np.pi * (0.11 + 0.004 * sub) * tt[None, :] + 0.7 * sub
    )

    if activity == "walking":
        swing = 0.085 * movement
        amp = (
            amp
            + swing * np.sin(2 * np.pi * 1.75 * tt[None, :] + phase)
            + 0.35 * swing * np.sin(2 * np.pi * 3.5 * tt[None, :] + 0.5 * phase)
            + 0.45 * swing * np.sin(2 * np.pi * 0.55 * tt[None, :])
        )
    elif activity == "standing":
        amp = amp + (0.010 + 0.002 * movement) * np.sin(
            2 * np.pi * 0.25 * tt[None, :] + 0.06 * sub
        )
    elif activity == "sitting":
        step = 0.10 * movement * 0.5 * (
            1.0 + np.tanh((tt - (t0 + 0.60 * seconds)) / 0.18)
        )
        amp = (
            amp
            + (0.004 + 0.002 * movement) * np.sin(2 * np.pi * 0.30 * tt[None, :])
            + step[None, :] * np.cos(0.5 * sub)
        )
    elif activity == "lying":
        amp = (
            amp
            + 0.030 * movement * np.sin(2 * np.pi * 0.12 * tt[None, :] + 0.1 * sub)
            + 0.004 * np.sin(2 * np.pi * 0.20 * tt[None, :])
        )
    elif activity == "bending":
        bump = 0.30 * movement * _gaussian(tt, t0 + 0.45 * seconds, 0.18)
        amp = (
            amp
            + bump[None, :] * np.cos(0.7 * sub)
            + 0.018 * movement * np.sin(2 * np.pi * 0.9 * tt[None, :] + phase)
        )
    elif activity == "empty":
        # No person: only the static profile, the room ripple and noise.
        pass
    else:  # falling
        impact_at = t0 + 0.40 * seconds
        sway = 0.025 * movement * np.sin(2 * np.pi * 1.1 * tt[None, :] + phase) * np.clip(
            (impact_at - tt) / 0.5, 0.0, 1.0
        )
        impact = 1.00 * movement * _gaussian(tt, impact_at, 0.030)
        ringing = (
            0.22
            * movement
            * np.exp(-np.clip(tt - impact_at, 0.0, None) / 0.18)
            * np.sin(2 * np.pi * 6.0 * np.clip(tt - impact_at, 0.0, None))
            * (tt >= impact_at)
        )
        stillness = np.where(tt >= impact_at, 0.03, 1.0)
        breathing = 0.012 * np.sin(2 * np.pi * 0.25 * tt[None, :] + 0.05 * sub)
        amp = amp + sway + (impact[None, :] + ringing[None, :]) * np.cos(0.4 * sub)
        amp = amp + breathing * stillness[None, :]

    amp = np.asarray(amp, dtype=np.float64).T  # -> samples x subcarriers
    # Real CSI amplitude drifts smoothly; white noise per cell would look like
    # static. Smooth only the noise term so sharp fall impacts are preserved.
    raw = generator.standard_normal((count, SUBSCARRIERS))
    kernel = np.ones(5) / 5.0
    smoothed = np.apply_along_axis(
        lambda column: np.convolve(column, kernel, mode="same"), 0, raw
    ) * np.sqrt(kernel.size)
    amp = amp + noise * smoothed
    amp = amp + 0.45 * noise * generator.standard_normal((count, 1))
    return np.clip(amp, 0.35, 1.8).astype(np.float32)


def _as_window(amp: np.ndarray, fs: float = SAMPLE_RATE) -> Window:
    return Window(
        ts=0.0,
        amps=amp,
        rssi=np.full(amp.shape[0], -45.0, dtype=np.float32),
        duration=amp.shape[0] / fs,
    )


def _demo_extras(amp: np.ndarray, fs: float = SAMPLE_RATE) -> dict[str, float]:
    """Shape descriptors for generated windows only."""
    trace = amp.mean(axis=1).astype(np.float64)
    diff = np.diff(trace)
    peak_slope = float(np.max(np.abs(diff)) * fs) if diff.size else 0.0
    fast_std = float(np.std(diff) * fs) if diff.size else 0.0

    kernel = max(3, int(round(0.25 * fs)))
    if trace.size >= kernel:
        smooth = np.convolve(trace, np.ones(kernel) / kernel, mode="valid")
    else:
        smooth = trace
    slow_std = float(np.std(smooth))

    window = max(3, int(round(0.25 * fs)))
    if diff.size >= window:
        energy = np.convolve(diff**2, np.ones(window) / window, mode="valid")
        rms = np.sqrt(energy)
        top = float(rms.max())
        quiet = float(np.mean(rms < 0.20 * top)) if top > 0 else 1.0
    else:
        quiet = 1.0

    edge = max(4, trace.size // 5)
    recovery = float(np.std(trace[-edge:]) / (np.std(trace[:edge]) + 1e-6))
    shift = float(np.mean(trace[-edge:]) - np.mean(trace[:edge]))

    centred = trace - trace.mean()
    spectrum = np.abs(np.fft.rfft(centred)) ** 2
    freqs = np.fft.rfftfreq(centred.size, d=1.0 / fs)
    total = float(spectrum.sum()) + 1e-12
    breath = float(spectrum[(freqs >= 0.18) & (freqs <= 0.35)].sum() / total)
    drift = float(spectrum[(freqs > 0.02) & (freqs < 0.15)].sum() / total)

    return {
        "demo_peak_slope": peak_slope,
        "demo_fast_std": fast_std,
        "demo_slow_std": slow_std,
        "demo_quiet_frac": quiet,
        "demo_recovery": recovery,
        "demo_breath_power": breath,
        "demo_drift_power": drift,
        "demo_shift": shift,
    }


def window_features(amp: np.ndarray) -> dict[str, float]:
    """Generated-window feature vector: real feature contract plus demo extras.

    Base features are computed on a 50 Hz view of the 100 Hz animation to keep
    a live update under a second.
    """
    base = features.extract(_as_window(amp[::2], fs=SAMPLE_RATE / 2), fs=SAMPLE_RATE / 2)
    base.update(_demo_extras(amp))
    return base


def demo_vector(feats: dict[str, float]) -> np.ndarray:
    return np.array([feats[name] for name in DEMO_VECTOR_NAMES], dtype=np.float64)


@dataclass
class DemoModel:
    """A classifier fitted to generated windows, with its synthetic score."""

    model: object
    labels: list[str]
    accuracy: float
    report: object  # pandas.DataFrame
    confusion: np.ndarray
    rows: int
    train_rows: int
    test_rows: int

    def predict(self, amp: np.ndarray) -> tuple[str, float]:
        vector = demo_vector(window_features(amp))[None, :]
        proba = self.model.predict_proba(vector)[0]
        best = int(np.argmax(proba))
        return str(self.model.classes_[best]), float(proba[best])


def build_demo_model(seed: int = 7, rows_per_activity: int = 70) -> DemoModel:
    """Fit the demo classifier on generated windows and score a holdout split.

    This is the number the "holdout score" banner refers to: it measures how
    well generated patterns are separated from other generated patterns. It
    says nothing about a person in a room.
    """
    import pandas as pd
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
    from sklearn.model_selection import train_test_split

    rng = np.random.default_rng(seed)
    rows: list[np.ndarray] = []
    labels: list[str] = []
    for activity in ACTIVITIES:
        for _ in range(rows_per_activity):
            amp = generate_window(
                activity,
                noise=float(rng.uniform(0.010, 0.075)),
                room_factor=float(rng.uniform(0.6, 2.0)),
                movement=float(rng.uniform(0.6, 2.4)),
                t0=float(rng.uniform(0.0, 30.0)),
                rng=rng,
            )
            rows.append(demo_vector(window_features(amp)))
            labels.append(activity)

    x = np.asarray(rows, dtype=np.float64)
    y = np.asarray(labels)
    x_train, x_test, y_train, y_test = train_test_split(
        x, y, test_size=0.3, random_state=seed, stratify=y
    )
    model = RandomForestClassifier(
        n_estimators=200, class_weight="balanced", random_state=seed, n_jobs=-1
    )
    model.fit(x_train, y_train)
    predicted = model.predict(x_test)
    present = [a for a in ACTIVITIES if a in set(y)]
    report = pd.DataFrame(
        classification_report(
            y_test, predicted, labels=present, output_dict=True, zero_division=0
        )
    ).T
    confusion = confusion_matrix(y_test, predicted, labels=present)

    return DemoModel(
        model=model,
        labels=present,
        accuracy=float(accuracy_score(y_test, predicted)),
        report=report,
        confusion=confusion,
        rows=int(len(y)),
        train_rows=int(len(y_train)),
        test_rows=int(len(y_test)),
    )


__all__ = [
    "ACTIVITIES",
    "SEQUENCE",
    "SAMPLE_RATE",
    "SUBSCARRIERS",
    "WINDOW_SECONDS",
    "DEMO_FEATURE_NAMES",
    "DEMO_VECTOR_NAMES",
    "DemoModel",
    "build_demo_model",
    "demo_vector",
    "generate_window",
    "window_features",
    "FEATURE_NAMES",
]
