"""Signal processing helpers for CSI amplitude streams.

Kept separate from feature extraction so each piece can be unit-tested and
replaced (this is the part of the project that becomes "research").
"""

from __future__ import annotations

import numpy as np
from scipy import signal


def hampel(x: np.ndarray, k: int = 3, n_sigma: float = 3.0) -> np.ndarray:
    """Replace isolated spikes (dropped packets, AGC changes) with the local median."""
    x = np.asarray(x, dtype=np.float64)
    if x.size < 2 * k + 1:
        return x.copy()
    out = x.copy()
    for i in range(k, x.size - k):
        window = x[i - k : i + k + 1]
        med = np.median(window)
        mad = np.median(np.abs(window - med))
        if mad == 0:
            continue
        if abs(x[i] - med) > n_sigma * 1.4826 * mad:
            out[i] = med
    return out


def bandpass(
    x: np.ndarray,
    fs: float,
    low: float = 0.5,
    high: float = 10.0,
    order: int = 3,
) -> np.ndarray:
    """Butterworth band-pass, safe at the Nyquist edge for short windows."""
    x = np.asarray(x, dtype=np.float64)
    if x.size < 12 or fs <= 0:
        return x - np.mean(x)
    nyq = fs / 2.0
    high = min(high, nyq * 0.95)
    low = max(low, 0.05)
    if not 0 < low < high < nyq:
        return x - np.mean(x)
    sos = signal.butter(order, [low / nyq, high / nyq], btype="bandpass", output="sos")
    return signal.sosfiltfilt(sos, x)


def spectral_features(x: np.ndarray, fs: float) -> dict[str, float]:
    """Peak frequency, band-power ratio and spectral entropy of a motion trace."""
    x = np.asarray(x, dtype=np.float64)
    if x.size < 8 or fs <= 0:
        return {"peak_hz": 0.0, "band_ratio": 0.0, "entropy": 0.0}

    x = x - np.mean(x)
    freqs, power = signal.welch(x, fs=fs, nperseg=min(256, x.size))
    power = np.atleast_1d(power)
    if power.sum() <= 0:
        return {"peak_hz": 0.0, "band_ratio": 0.0, "entropy": 0.0}

    motion_band = (freqs >= 0.5) & (freqs <= 8.0)
    total = power[(freqs > 0) & (freqs <= 15.0)]
    band = power[motion_band]
    peak_hz = float(freqs[motion_band][np.argmax(band)]) if band.size else 0.0
    band_ratio = float(band.sum() / total.sum()) if total.size and total.sum() > 0 else 0.0

    p = power[power > 0]
    p = p / p.sum()
    entropy = float(-np.sum(p * np.log2(p)) / np.log2(p.size)) if p.size > 1 else 0.0
    return {"peak_hz": peak_hz, "band_ratio": band_ratio, "entropy": entropy}


def subcarrier_profile(amps: np.ndarray) -> np.ndarray:
    """Mean amplitude per subcarrier, normalised by its own median."""
    profile = np.mean(amps, axis=0)
    denom = np.median(profile)
    if denom <= 0:
        return np.zeros_like(profile)
    return profile / denom


def motion_trace(amps: np.ndarray) -> np.ndarray:
    """Collapse a (time x subcarrier) block to one amplitude trace per sample."""
    return np.mean(amps, axis=1)


def motion_energy(amps: np.ndarray) -> float:
    """Mean absolute first difference of the collapsed trace.

    Scale depends on sample rate, so only compare it with itself (ratios,
    baselines) -- never across datasets recorded at different rates.
    """
    if amps.shape[0] < 2:
        return 0.0
    trace = motion_trace(amps)
    return float(np.mean(np.abs(np.diff(trace))))


def effective_rate(timestamps: np.ndarray) -> float:
    if timestamps.size < 2:
        return 0.0
    span = float(timestamps[-1] - timestamps[0])
    if span <= 0:
        return 0.0
    return (timestamps.size - 1) / span
