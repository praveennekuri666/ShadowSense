"""Turn one CSI window into a fixed-length feature vector.

`FEATURE_NAMES` is the contract between training (`software/train.py`), the
detector and the CSV logger: change it and retrain the model.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import config
from software import signal_processing as sp


@dataclass
class Window:
    ts: float  # timestamp of the newest sample in the window
    amps: np.ndarray  # (samples x subcarriers)
    rssi: np.ndarray  # (samples,)
    duration: float


FEATURE_NAMES: list[str] = [
    "motion",
    "motion_std",
    "motion_zcr",
    "amp_mean",
    "amp_std",
    "subcarrier_spread",
    "rssi_mean",
    "rssi_std",
    "peak_hz",
    "band_ratio",
    "entropy",
    "fs",
    "n_samples",
]


def extract(window: Window, fs: float | None = None) -> dict[str, float]:
    amps = window.amps
    rssi = window.rssi
    if fs is None or fs <= 0:
        fs = max(1.0, amps.shape[0] / max(window.duration, 1e-3))

    trace = sp.motion_trace(amps)
    trace = sp.hampel(trace)
    centred = trace - np.mean(trace)
    filtered = sp.bandpass(centred, fs, config.BAND_LOW_HZ, config.BAND_HIGH_HZ)

    # Movement is the RMS of the band-passed trace. Unlike a first difference it
    # does not scale with the sample rate, so baselines stay comparable.
    motion = float(np.std(filtered))
    diff = np.diff(filtered)
    motion_std = float(np.std(diff)) if diff.size else 0.0
    changes = np.diff(np.sign(filtered))
    motion_zcr = float(np.mean(changes != 0)) if changes.size else 0.0

    spec = sp.spectral_features(filtered, fs)

    profile = np.mean(amps, axis=0)
    spread = float(np.std(profile) / (np.mean(profile) + 1e-9))

    return {
        "motion": motion,
        "motion_std": motion_std,
        "motion_zcr": motion_zcr,
        "amp_mean": float(np.mean(profile)),
        "amp_std": float(np.std(amps)),
        "subcarrier_spread": spread,
        "rssi_mean": float(np.mean(rssi)) if rssi.size else 0.0,
        "rssi_std": float(np.std(rssi)) if rssi.size else 0.0,
        "peak_hz": spec["peak_hz"],
        "band_ratio": spec["band_ratio"],
        "entropy": spec["entropy"],
        "fs": float(fs),
        "n_samples": float(amps.shape[0]),
    }


def to_vector(features: dict[str, float]) -> np.ndarray:
    return np.array([features[name] for name in FEATURE_NAMES], dtype=np.float64)
