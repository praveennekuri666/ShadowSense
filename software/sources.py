"""Data sources: the hardware serial ports, and a scripted simulator.

Both expose the same interface so the dashboard and the CLI runner cannot
tell them apart -- except that the simulator stamps every packet with
`synthetic=True`, which the UI shows as a banner.

The simulator is for wiring up software and demos only. Its numbers must
never be reported as experimental results.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

import config
from software import protocol


@dataclass
class CsiPacket:
    ts: float  # host monotonic seconds
    amp: np.ndarray
    rssi: int
    synthetic: bool = False


@dataclass
class RadarPacket:
    ts: float
    presence: bool
    fall: bool
    motion: int
    synthetic: bool = False


# --------------------------------------------------------------------------
# Simulator
# --------------------------------------------------------------------------
# One 60 s loop: idle, walking, sitting, idle, a fall, idle, a fall look-alike
# (bending), idle, walking. The fall look-alike exists on purpose: it is the
# false-alarm case the fusion engine must refuse to confirm.
SCENARIO: list[tuple[str, float]] = [
    ("idle", 8.0),
    ("walk", 8.0),
    ("sit", 4.0),
    ("idle", 5.0),
    ("fall", 8.0),
    ("idle", 6.0),
    ("bend", 5.0),
    ("idle", 6.0),
    ("walk", 6.0),
    ("idle", 6.0),
]


def _motion_level(state: str, t_in_state: float) -> float:
    """Relative body movement, roughly 0 (still) to 1 (violent)."""
    if state == "idle":
        return 0.04
    if state == "walk":
        return 0.75 + 0.08 * math.sin(2 * math.pi * 0.7 * t_in_state)
    if state == "sit":
        return max(0.10, 0.45 - 0.09 * t_in_state)
    if state == "fall":
        if t_in_state < 1.2:
            return 1.6  # impact
        if t_in_state < 3.0:
            return max(0.05, 1.6 - 0.85 * (t_in_state - 1.2))
        return 0.03  # on the floor, not moving
    if state == "bend":
        if t_in_state < 0.5:
            return 0.9
        if t_in_state < 1.6:
            return 0.30
        return 0.05
    return 0.04


class Simulator:
    """Produces CSI at ~100 Hz and radar at ~5 Hz on a wall-clock schedule."""

    def __init__(
        self,
        scenario: list[tuple[str, float]] | None = None,
        acceleration: float = 1.0,
        seed: int = 7,
        nsubs: int = config.CSI_SUBCARRIERS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.scenario = scenario or SCENARIO
        self.acceleration = max(0.1, acceleration)
        self.total = sum(d for _, d in self.scenario)
        self.nsubs = nsubs
        # A wall clock is right for the dashboards; run_sim.py passes a virtual
        # one so the same script produces the same packets on every machine.
        self._clock = clock or time.monotonic
        self.t0 = self._clock()
        self._next_csi = 0.0
        self._next_radar = 0.0
        self._rng = np.random.default_rng(seed)
        self._phi = np.linspace(0, 2 * math.pi, nsubs, endpoint=False)

    # -- geometry of the script -------------------------------------------
    def _state_at(self, t: float) -> tuple[str, float]:
        t = t % self.total
        for state, duration in self.scenario:
            if t < duration:
                return state, t
            t -= duration
        return "idle", 0.0

    @property
    def position(self) -> tuple[str, float]:
        return self._state_at((self._clock() - self.t0) * self.acceleration)

    # -- packet generation -------------------------------------------------
    def _csi(self, t: float) -> CsiPacket:
        state, t_in = self._state_at(t)
        mot = _motion_level(state, t_in)
        phase = 2 * math.pi * 1.4 * t
        # Movement is coherent in time across subcarriers but has a different
        # sensitivity per subcarrier (gain >= 0), which is how real CSI behaves:
        # a shared oscillation, not independent noise.
        gain = 0.5 + 0.5 * np.cos(self._phi)
        amp = (
            1.0
            + 0.06 * self._rng.standard_normal(self.nsubs)
            + mot
            * gain
            * (0.30 * np.sin(phase) + 0.12 * np.sin(2.2 * phase + 0.4))
        )
        rssi = int(round(-45 - 6 * mot + 2 * self._rng.standard_normal()))
        return CsiPacket(
            ts=self.t0 + t, amp=np.abs(amp).astype(np.float32), rssi=rssi, synthetic=True
        )

    def _radar(self, t: float) -> RadarPacket:
        state, t_in = self._state_at(t)
        mot = _motion_level(state, t_in)
        fall = state == "fall"  # the sensor latches its fall state for the segment
        return RadarPacket(
            ts=self.t0 + t,
            presence=True,  # the person is in the room throughout
            fall=fall,
            motion=int(min(255, mot * 255)),
            synthetic=True,
        )

    def read(self) -> tuple[list[CsiPacket], list[RadarPacket]]:
        now = (self._clock() - self.t0) * self.acceleration
        csi: list[CsiPacket] = []
        radar: list[RadarPacket] = []
        step = 1.0 / config.CSI_RATE_HZ
        while self._next_csi <= now:
            csi.append(self._csi(self._next_csi))
            self._next_csi += step
        rstep = 1.0 / config.RADAR_RATE_HZ
        while self._next_radar <= now:
            radar.append(self._radar(self._next_radar))
            self._next_radar += rstep
        return csi, radar

    def close(self) -> None:
        pass

    @property
    def label(self) -> str:
        return "Simulated"


# --------------------------------------------------------------------------
# Hardware
# --------------------------------------------------------------------------
class SerialSource:
    """Reads one CSI port and (optionally) one radar port in background threads."""

    def __init__(
        self,
        csi_port: str | None = None,
        radar_port: str | None = None,
        baud: int = config.SERIAL_BAUD,
    ) -> None:
        import serial  # imported here so the simulator works without pyserial

        self._serial = serial
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=20000)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.decoders: dict[str, protocol.FrameDecoder] = {}
        self.errors: list[str] = []

        for kind, port in (("csi", csi_port), ("radar", radar_port)):
            if not port:
                continue
            try:
                ser = serial.Serial(port, baud, timeout=config.SERIAL_READ_TIMEOUT_S)
            except Exception as exc:  # noqa: BLE001 - surfaced in the UI
                self.errors.append(f"{port}: {exc}")
                continue
            self.decoders[kind] = protocol.FrameDecoder()
            thread = threading.Thread(
                target=self._reader, args=(ser, kind), daemon=True
            )
            thread.start()
            self._threads.append(thread)

        if not self.decoders:
            raise RuntimeError(
                "no serial port opened: " + ("; ".join(self.errors) or "none selected")
            )

    def _reader(self, ser, kind: str) -> None:
        decoder = self.decoders[kind]
        while not self._stop.is_set():
            try:
                data = ser.read(4096)
            except Exception as exc:  # noqa: BLE001
                self.errors.append(f"{kind}: {exc}")
                break
            if not data:
                continue
            now = time.monotonic()
            for msg_type, payload in decoder.feed(data):
                try:
                    if msg_type == protocol.TYPE_CSI:
                        frame = protocol.decode_csi(payload)
                        self._queue.put_nowait(
                            ("csi", CsiPacket(ts=now, amp=frame.amp, rssi=frame.rssi))
                        )
                    elif msg_type == protocol.TYPE_RADAR:
                        frame = protocol.decode_radar(payload)
                        self._queue.put_nowait(
                            (
                                "radar",
                                RadarPacket(
                                    ts=now,
                                    presence=frame.presence,
                                    fall=frame.fall,
                                    motion=frame.motion,
                                ),
                            )
                        )
                except Exception:  # noqa: BLE001 - one bad frame must not kill the stream
                    continue

    def read(self) -> tuple[list[CsiPacket], list[RadarPacket]]:
        csi: list[CsiPacket] = []
        radar: list[RadarPacket] = []
        while True:
            try:
                kind, packet = self._queue.get_nowait()
            except queue.Empty:
                break
            if kind == "csi":
                csi.append(packet)  # type: ignore[arg-type]
            else:
                radar.append(packet)  # type: ignore[arg-type]
        return csi, radar

    def close(self) -> None:
        self._stop.set()

    @property
    def label(self) -> str:
        return "Hardware"


def available_ports() -> list[str]:
    try:
        from serial.tools import list_ports
    except Exception:  # noqa: BLE001
        return []
    return [p.device for p in list_ports.comports()]
