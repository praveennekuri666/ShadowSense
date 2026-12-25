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
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

import config
from software import protocol

# Option H: the ceiling classic ESP32 (firmware/radar_bridge_bt) sends each
# 16-byte radar frame over Bluetooth Classic SPP. Windows exposes the paired
# device as an outgoing COM port, which SerialSource opens like any other serial
# radar port -- no special handling is needed here.
#
# Option C: a ceiling ESP32 (firmware/radar_bridge_wifi) broadcasts each
# 16-byte radar frame on UDP 5556. The monitor accepts it either through a
# receiver board (receiver_merged relays it over USB) or directly on the laptop.
UDP_RADAR_PORT = 5556
UDP_RADAR_PREFIX = "udp:"


def udp_radar_address(port: int = UDP_RADAR_PORT) -> str:
    """The Radar port box value that means "listen for Wi-Fi radar frames"."""
    return f"{UDP_RADAR_PREFIX}{port}"


def parse_radar_udp_port(radar_port: str | int | None) -> int | None:
    """Return the UDP port when ``radar_port`` is ``udp:PORT``, else None.

    Plain serial ports (``COM5``, ``/dev/ttyUSB0``) return None. ``udp`` without
    a number means the default port 5556.
    """
    if radar_port is None:
        return None
    if isinstance(radar_port, int):
        port = radar_port
    else:
        text = str(radar_port).strip().lower()
        if not (text == "udp" or text.startswith(UDP_RADAR_PREFIX)):
            return None
        raw = text[len(UDP_RADAR_PREFIX) :] if text.startswith(UDP_RADAR_PREFIX) else ""
        port = int(raw) if raw else UDP_RADAR_PORT
    if not 1 <= port <= 65535:
        raise ValueError(f"UDP radar port out of range: {port}")
    return port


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
    """Reads CSI / radar from serial ports and/or radar from a UDP port.

    ``radar_port`` is a serial port name (the Option H Bluetooth outgoing COM
    port is just a serial port name), ``udp:5556`` (see
    :func:`udp_radar_address`), or None. In the UDP case no serial radar port is
    opened; radar frames arrive directly from the ceiling ESP32.

    Board B's red LED / buzzer is driven by host -> board ALERT frames written
    on the CSI serial port (the receiver board's USB cable, Option H, B or C).
    """

    ALERT_HEARTBEAT_S = 1.0

    def __init__(
        self,
        csi_port: str | None = None,
        radar_port: str | None = None,
        baud: int = config.SERIAL_BAUD,
        radar_udp_port: int | None = None,
    ) -> None:
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=20000)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.decoders: dict[str, protocol.FrameDecoder] = {}
        self.errors: list[str] = []
        self._csi_serial = None
        self._write_lock = threading.Lock()
        self._alert_seq = 0
        self._alert_on = False
        self._alert_sent_at = 0.0

        udp_port = radar_udp_port if radar_udp_port is not None else parse_radar_udp_port(radar_port)
        if udp_port is not None:
            radar_port = None  # the Wi-Fi radar replaces the serial radar port

        for kind, port in (("csi", csi_port), ("radar", radar_port)):
            if not port or str(port).strip().lower() == "none":
                continue
            try:
                import serial  # imported lazily so radar-only UDP needs no pyserial

                ser = serial.Serial(port, baud, timeout=config.SERIAL_READ_TIMEOUT_S)
            except Exception as exc:  # noqa: BLE001 - surfaced in the UI
                self.errors.append(f"{port}: {exc}")
                continue
            self.decoders[kind] = protocol.FrameDecoder()
            if kind == "csi":
                self._csi_serial = ser
            thread = threading.Thread(target=self._reader, args=(ser, kind), daemon=True)
            thread.start()
            self._threads.append(thread)

        if udp_port is not None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.bind(("0.0.0.0", int(udp_port)))
                sock.settimeout(0.5)
            except OSError as exc:
                self.errors.append(f"udp:{udp_port}: {exc}")
                sock.close()
            else:
                self.decoders["radar"] = protocol.FrameDecoder()
                thread = threading.Thread(target=self._udp_reader, args=(sock, "radar"), daemon=True)
                thread.start()
                self._threads.append(thread)

        if not self.decoders:
            raise RuntimeError(
                "no input opened: " + ("; ".join(self.errors) or "none selected")
            )

    def _publish(self, decoder: protocol.FrameDecoder, data: bytes, kind: str, now: float) -> None:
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
            except queue.Full:
                continue
            except Exception:  # noqa: BLE001 - one bad frame must not kill the stream
                continue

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
            self._publish(decoder, data, kind, time.monotonic())

    def _udp_reader(self, sock: socket.socket, kind: str) -> None:
        decoder = self.decoders[kind]
        try:
            while not self._stop.is_set():
                try:
                    data, _address = sock.recvfrom(2048)
                except socket.timeout:
                    continue
                except OSError as exc:
                    if not self._stop.is_set():
                        self.errors.append(f"{kind} udp: {exc}")
                    break
                if data:
                    self._publish(decoder, data, kind, time.monotonic())
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def set_board_alert(self, on: bool, now: float | None = None) -> bool:
        """Ask board B to turn its GPIO6 red LED / buzzer output on or off.

        Returns True when a frame was actually written. The command goes only
        on the CSI serial port (board B's USB cable). While on, the same ON
        frame is re-sent at most once per ``ALERT_HEARTBEAT_S`` as a heartbeat;
        board B also times out on its own if the host stops sending. A no-op
        when no CSI serial port is open (simulated run, or a missing board).
        """
        ser = self._csi_serial
        if ser is None:
            return False
        want = bool(on)
        stamp = time.monotonic() if now is None else float(now)
        with self._write_lock:
            if want == self._alert_on:
                if not want or (stamp - self._alert_sent_at) < self.ALERT_HEARTBEAT_S:
                    return False
            self._alert_seq = (self._alert_seq + 1) & 0xFFFF
            frame = protocol.encode_alert(want, seq=self._alert_seq)
            try:
                ser.write(frame)
            except Exception as exc:  # noqa: BLE001 - a dead port must not crash the alarm
                self.errors.append(f"alert: {exc}")
                return False
            self._alert_on = want
            self._alert_sent_at = stamp
            return True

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
        # Best effort: release the board's LED/buzzer when the session closes.
        self.set_board_alert(False)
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
