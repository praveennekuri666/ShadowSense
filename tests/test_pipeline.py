"""Burst handling and radar/window alignment.

Both of these were live bugs found by varying the simulation speed:

* a large batch of packets could evict samples from the ring buffer before any
  window was built from them;
* only the last radar frame of a batch was kept, so every window in that batch
  was compared against a sample that might be seconds away from it.
"""

from __future__ import annotations

import numpy as np

from software.pipeline import Engine
from software.sources import CsiPacket, RadarPacket

NSUBS = 8


class FakeSource:
    label = "fake"
    synthetic = True

    def __init__(self) -> None:
        self.csi: list[CsiPacket] = []
        self.radar: list[RadarPacket] = []
        self.errors: list[str] = []

    def read(self):
        csi, radar = self.csi, self.radar
        self.csi, self.radar = [], []
        return csi, radar

    def close(self) -> None:
        pass


def _engine() -> tuple[Engine, FakeSource]:
    source = FakeSource()
    return Engine(source=source, use_logger=False), source


def test_radar_is_matched_by_time_not_by_position_in_the_batch():
    engine, _ = _engine()
    engine.radar_history.append(RadarPacket(ts=1.0, presence=True, fall=True, motion=200))
    engine.radar_history.append(RadarPacket(ts=3.0, presence=True, fall=False, motion=5))

    assert engine._radar_at(2.0).fall is True
    assert engine._radar_at(3.5).fall is False
    # Before the first frame there is nothing to report.
    assert engine._radar_at(0.5) is None


def test_stale_radar_is_not_treated_as_available():
    engine, _ = _engine()
    engine.radar_history.append(RadarPacket(ts=1.0, presence=True, fall=True, motion=200))
    assert engine._radar_at(3.0) is not None
    assert engine._radar_at(120.0) is None


def test_a_large_batch_is_not_lost_to_the_ring_buffer():
    # 25 s of packets delivered in one poll: longer than the 20 s buffer, so a
    # push-everything-then-drain loop would silently drop the first windows.
    engine, source = _engine()
    rng = np.random.default_rng(0)
    rate = 100.0
    for i in range(int(25 * rate)):
        t = i / rate
        source.csi.append(
            CsiPacket(ts=t, amp=1.0 + 0.2 * rng.standard_normal(NSUBS).astype(np.float32), rssi=-45)
        )

    engine.poll()
    expected = int((25.0 - 2.0) / 0.5) + 1  # 47
    assert engine.windows >= expected - 2, f"only {engine.windows} of ~{expected} windows survived"
    assert engine.packets == int(25 * rate)


def test_snapshot_reports_activity_alongside_the_fall_score():
    # Activity is reported, not used as a trigger. A still room must surface as
    # "unknown": guessing "lying" here would be a fabricated posture.
    engine, source = _engine()
    for i in range(int(6 * 100)):
        source.csi.append(
            CsiPacket(ts=i / 100.0, amp=np.ones(NSUBS, dtype=np.float32), rssi=-45)
        )
    engine.poll()

    snapshot = engine.snapshot()
    assert snapshot["activity"] == "unknown"
    assert snapshot["activity_kind"] == "heuristic"
    assert 0.0 <= snapshot["activity_conf"] <= 1.0


def test_polling_in_small_chunks_matches_one_big_chunk():
    rng = np.random.default_rng(1)
    rate = 100.0

    def feed(chunk: int) -> int:
        engine, source = _engine()
        total = int(12 * rate)
        for start in range(0, total, chunk):
            for i in range(start, min(start + chunk, total)):
                t = i / rate
                source.csi.append(
                    CsiPacket(
                        ts=t,
                        amp=1.0 + 0.2 * rng.standard_normal(NSUBS).astype(np.float32),
                        rssi=-45,
                    )
                )
            engine.poll()
        return engine.windows

    big = feed(10_000)
    small = feed(25)
    assert big == small, f"chunking changed the window count: {big} vs {small}"
