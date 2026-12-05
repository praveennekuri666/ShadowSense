"""The windowizer is where a live stream turns into rows. Two failure modes
have already shown up here once each, so both are pinned:

1. after a poll gap it used to emit one window per call and fall behind;
2. after a long pause it used to replay thousands of empty slots.
"""

from __future__ import annotations

import numpy as np

import config
from software.pipeline import Windowizer

RATE = 100.0
STEP = 1.0 / RATE
NSUBS = 8


def _amp(value: float = 1.0) -> np.ndarray:
    return np.full(NSUBS, value, dtype=np.float32)


def _feed(wz: Windowizer, start: float, end: float) -> list:
    windows = []
    t = start
    while t < end:
        wz.push(t, _amp(), -45)
        windows.extend(wz.drain())
        t += STEP
    return windows


def test_grid_is_exactly_the_stride():
    wz = Windowizer()
    windows = _feed(wz, 0.0, 10.0)
    stamps = [w.ts for w in windows]
    assert len(windows) >= 15, f"expected ~16 windows in 10 s, got {len(windows)}"
    gaps = np.diff(stamps)
    np.testing.assert_allclose(gaps, config.WINDOW_STRIDE_SEC, atol=1e-9)


def test_every_window_covers_its_full_span():
    wz = Windowizer()
    for window in _feed(wz, 0.0, 12.0):
        assert window.amps.shape[0] >= config.MIN_WINDOW_SAMPLES
        assert window.amps.shape[1] == NSUBS
        # A window that spans a discontinuity is a bug, not a window.
        assert window.duration <= config.WINDOW_SEC + 1e-6


def test_catches_up_after_a_short_poll_gap():
    # Simulates the dashboard not polling for 3 s: the backlog must be emitted
    # in one drain, not one window per subsequent poll.
    wz = Windowizer()
    _feed(wz, 0.0, 6.0)
    before = wz._last_emit
    for t in np.arange(6.0, 9.0, STEP):
        wz.push(float(t), _amp(), -45)
    burst = wz.drain()
    assert len(burst) >= 4, "backlog was not drained"
    assert wz._last_emit > before


def test_long_pause_resyncs_instead_of_replaying_empty_slots():
    wz = Windowizer()
    _feed(wz, 0.0, 6.0)
    # A ten minute gap, then data again.
    resumed = _feed(wz, 600.0, 606.0)
    assert len(resumed) <= 20, f"replayed the gap: {len(resumed)} windows"
    assert resumed, "no windows after resuming"


def test_empty_drain_is_safe():
    wz = Windowizer()
    assert wz.drain() == []
    wz.push(0.0, _amp(), -45)
    assert wz.drain() == []
