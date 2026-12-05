"""The scripted simulator must be reproducible when given a virtual clock.

`run_sim.py` is a pass/fail gate, and the gate is only worth having if the same
script produces the same packets on every machine. With the wall clock, a
loaded machine can drift the poll interval past `CONFIRM_SEC` and fail a run
that passes when idle -- which is exactly what happened once on 5 Dec 2026.
"""

from __future__ import annotations

import config
from run_sim import VirtualClock
from software.sources import Simulator


def _run_once(steps: int = 200, dt: float = 0.01):
    clock = VirtualClock()
    sim = Simulator(clock=clock)
    packets = []
    for _ in range(steps):
        clock.advance(dt)
        csi, radar = sim.read()
        packets.extend((p.ts, tuple(p.amp), p.rssi) for p in csi)
        packets.extend((p.ts, p.presence, p.fall, p.motion) for p in radar)
    return packets


def test_virtual_clock_makes_the_simulator_reproducible():
    assert _run_once() == _run_once()


def test_virtual_clock_advances_simulated_time_at_the_configured_rate():
    clock = VirtualClock()
    sim = Simulator(clock=clock)
    clock.advance(1.0)
    csi, radar = sim.read()
    # Inclusive boundaries: the packet at t=0 and the packet at t=1.0 both
    # belong to the first second, so allow one extra on each stream.
    assert abs(len(csi) - config.CSI_RATE_HZ) <= 2
    assert abs(len(radar) - config.RADAR_RATE_HZ) <= 1
