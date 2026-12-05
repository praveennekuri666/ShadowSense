"""The engine: buffers CSI packets into windows, scores them, fuses the result.

`Engine.poll()` is the only method the UI and the CLI need. It drains whatever
the source has produced since the last call, emits at most a few decisions, and
keeps a rolling snapshot for the dashboard.
"""

from __future__ import annotations

import bisect
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

import config
from software import activity as activity_mod
from software import detector as detector_mod
from software import features, signal_processing as sp
from software.features import Window
from software.fusion import Decision, Evidence, FusionEngine, State
from software.logger import CsvLogger
from software.sources import CsiPacket, RadarPacket, Simulator


class Windowizer:
    """Groups packets into overlapping time windows."""

    def __init__(
        self,
        window_sec: float = config.WINDOW_SEC,
        stride_sec: float = config.WINDOW_STRIDE_SEC,
        min_samples: int = config.MIN_WINDOW_SAMPLES,
    ) -> None:
        self.window_sec = window_sec
        self.stride_sec = stride_sec
        self.min_samples = min_samples
        self._ts: list[float] = []
        self._amps: list[np.ndarray] = []
        self._rssi: list[int] = []
        self._last_emit: float | None = None

    def push(self, ts: float, amp: np.ndarray, rssi: int) -> None:
        self._ts.append(ts)
        self._amps.append(amp)
        self._rssi.append(rssi)
        # Never hold more than ~20 s, even if windows are not being drained.
        cutoff = ts - 20.0
        keep = 0
        while keep < len(self._ts) and self._ts[keep] < cutoff:
            keep += 1
        if keep:
            del self._ts[:keep]
            del self._amps[:keep]
            del self._rssi[:keep]

    def drain(self) -> list[Window]:
        """Emit every window whose end has been reached, on a fixed time grid."""
        out: list[Window] = []
        if (
            self._last_emit is not None
            and self._ts
            and self._ts[-1] - self._last_emit > 10 * self.stride_sec
        ):
            # After a long pause (UI closed, source reconnected) do not replay
            # thousands of empty slots: resync the grid to the newest data.
            self._last_emit = self._ts[-1] - self.window_sec
        while len(self._ts) >= self.min_samples:
            if self._last_emit is None:
                end = self._ts[0] + self.window_sec
            else:
                end = self._last_emit + self.stride_sec
            if self._ts[-1] < end:
                break

            hi = bisect.bisect_right(self._ts, end)
            lo = bisect.bisect_left(self._ts, end - self.window_sec)
            self._last_emit = end
            if hi - lo < self.min_samples:
                continue  # sparse stretch (dropped packets): skip this slot

            block = self._amps[lo:hi]
            nsubs = min(len(a) for a in block)
            matrix = np.vstack([a[:nsubs] for a in block]).astype(np.float32)
            out.append(
                Window(
                    ts=end,
                    amps=matrix,
                    rssi=np.array(self._rssi[lo:hi], dtype=np.float32),
                    duration=max(1e-3, end - self._ts[lo]),
                )
            )
        return out


class Engine:
    def __init__(
        self,
        source=None,
        use_logger: bool = True,
        source_mode: str = config.SOURCE_MODE,
        acceleration: float = config.SIM_ACCELERATION,
        session: str = config.SESSION_LABEL,
    ) -> None:
        self.mode = source_mode
        if source is None:
            if source_mode == "live":
                from software.sources import SerialSource

                source = SerialSource()
            else:
                source = Simulator(acceleration=acceleration)
        self.source = source
        self.synthetic = bool(getattr(source, "synthetic", source_mode == "simulated"))

        self.windowizer = Windowizer()
        self.detector = detector_mod.build_detector()
        self.activity_classifier = activity_mod.build_activity_classifier()
        self.fusion = FusionEngine()
        self.logger = CsvLogger(
            source="simulated" if source_mode == "simulated" else "hardware",
            enabled=use_logger,
            session=session,
        )
        self.logger.write_session_metadata(
            started=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            window_sec=config.WINDOW_SEC,
            stride_sec=config.WINDOW_STRIDE_SEC,
            detector=getattr(self.detector, "kind", "unknown"),
            activity_classifier=getattr(self.activity_classifier, "kind", "unknown"),
            room=config.ROOM_ID,
            radar_height_cm=config.RADAR_HEIGHT_CM,
            synthetic=self.synthetic,
            acceleration=acceleration,
        )

        self.motions: deque[float] = deque(maxlen=400)
        self.history: deque[dict] = deque(maxlen=600)
        self.events: deque[Decision] = deque(maxlen=50)
        self.last_radar: RadarPacket | None = None
        self.radar_history: deque[RadarPacket] = deque(maxlen=240)
        self.last_features: dict[str, float] = {}
        self.last_activity = activity_mod.Activity(
            activity_mod.UNKNOWN, 0.0, getattr(self.activity_classifier, "kind", "heuristic")
        )
        self.last_prob = 0.0
        self.last_motion_rel = 0.0
        self.baseline = 0.0
        self.last_amplitude = np.zeros(config.CSI_SUBCARRIERS, dtype=np.float32)
        self.csi_alert_until = 0.0
        self.windows = 0
        self.confirmed = 0
        self.uncertain = 0
        self.started = time.monotonic()
        self.packets = 0

    # ------------------------------------------------------------------
    def poll(self) -> list[Decision]:
        csi_packets: list[CsiPacket]
        radar_packets: list[RadarPacket]
        csi_packets, radar_packets = self.source.read()

        if radar_packets:
            for packet in radar_packets:
                self.radar_history.append(packet)
            self.last_radar = radar_packets[-1]

        decisions: list[Decision] = []
        for packet in csi_packets:
            self.windowizer.push(packet.ts, packet.amp, packet.rssi)
            self.packets += 1
            # Drain while feeding. A batch of packets (after a stall, or a fast
            # simulation) must not push the oldest samples out of the buffer
            # before a window can be built from them.
            decisions.extend(self._drain())
        decisions.extend(self._drain())
        return decisions

    def _radar_at(self, ts: float) -> RadarPacket | None:
        """Newest radar frame at or before `ts`, if it is still fresh.

        Radar arrives at 5 Hz while a window is 2 s wide, so "the last packet
        we happened to receive" is the wrong sample for most windows -- and in
        a batch it is the wrong sample for all of them.
        """
        for packet in reversed(self.radar_history):
            if packet.ts <= ts + 1e-3:
                if ts - packet.ts > config.RADAR_STALE_S:
                    return None
                return packet
        return None

    def _drain(self) -> list[Decision]:
        out: list[Decision] = []
        for window in self.windowizer.drain():
            decision = self._process(window)
            if decision is not None:
                out.append(decision)
        return out

    def _process(self, window: Window) -> Decision | None:
        self.windows += 1
        feats = features.extract(window)
        motion = feats["motion"]
        self.motions.append(motion)

        recent = np.asarray(self.motions, dtype=np.float64)
        probe = recent[: -config.BASELINE_SKIP] if recent.size > config.BASELINE_SKIP else recent
        baseline_window = probe[-config.BASELINE_WINDOW :]
        baseline = float(np.median(baseline_window)) if baseline_window.size >= 5 else 0.0
        self.baseline = baseline
        motion_rel = (motion / baseline) if baseline > 0 else 0.0

        prob = self.detector.probability(feats, recent)
        if prob >= config.CSI_PROB_HIGH:
            self.csi_alert_until = window.ts + config.CSI_ALERT_HOLD_S
        # Latch the alert so a brief drop between windows cannot cancel it, but
        # release it as soon as the person is clearly moving again.
        if motion_rel > config.CSI_CLEAR_MOTION_RATIO:
            self.csi_alert_until = 0.0
        csi_fall = window.ts <= self.csi_alert_until

        # Reported, not used as a trigger: activity comes after the CSI decision
        # so a "lying" label can never create a fall on its own.
        self.last_activity = self.activity_classifier.classify(feats, motion_rel, prob)

        radar = self._radar_at(window.ts)
        radar_available = radar is not None

        evidence = Evidence(
            csi_prob=prob,
            csi_fall=csi_fall,
            radar_fall=bool(radar.fall) if radar and radar_available else False,
            radar_presence=bool(radar.presence) if radar and radar_available else False,
            radar_available=radar_available,
            motion=motion,
            motion_rel=motion_rel,
        )
        decision = self.fusion.update(window.ts, evidence)

        self.last_features = feats
        self.last_prob = prob
        self.last_motion_rel = motion_rel
        self.last_amplitude = sp.subcarrier_profile(window.amps).astype(np.float32)

        self.logger.log_window(
            window.ts,
            feats,
            prob,
            csi_fall,
            activity=self.last_activity.label,
            activity_conf=self.last_activity.confidence,
        )
        self.history.append(
            {
                "ts": window.ts,
                "motion_rel": motion_rel,
                "csi_prob": prob,
                "state": self.fusion.state.value,
            }
        )

        # Warm-up: no baseline means no honest ratio, so emit no decisions yet.
        if self.windows <= config.WARMUP_WINDOWS:
            return None

        if decision is not None:
            self.events.append(decision)
            self.logger.log_event(decision)
            if decision.state is State.CONFIRMED:
                self.confirmed += 1
            elif decision.state is State.UNCERTAIN:
                self.uncertain += 1
                self.pending_uncertain = decision
        return decision

    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        radar = self.last_radar
        now = time.monotonic()
        return {
            "mode": getattr(self.source, "label", self.mode),
            "synthetic": self.synthetic,
            "state": self.fusion.state.value,
            "csi_prob": self.last_prob,
            "csi_kind": getattr(self.detector, "kind", "unknown"),
            "activity": self.last_activity.label,
            "activity_conf": self.last_activity.confidence,
            "activity_kind": self.last_activity.kind,
            "motion": self.last_features.get("motion", 0.0),
            "motion_rel": self.last_motion_rel,
            "baseline": self.baseline,
            "radar_available": radar is not None
            and (now - radar.ts) <= config.RADAR_STALE_S,
            "radar_presence": bool(radar.presence) if radar else False,
            "radar_fall": bool(radar.fall) if radar else False,
            "radar_motion": int(radar.motion) if radar else 0,
            "radar_age": (now - radar.ts) if radar else None,
            "history": list(self.history),
            "events": [d.as_row() for d in reversed(self.events)],
            "amplitude": self.last_amplitude,
            "windows": self.windows,
            "packets": self.packets,
            "confirmed": self.confirmed,
            "uncertain": self.uncertain,
            "uptime": now - self.started,
            "errors": list(getattr(self.source, "errors", [])),
        }

    def reset(self) -> None:
        self.windowizer = Windowizer()
        self.fusion.reset()
        self.motions.clear()
        self.history.clear()
        self.events.clear()
        self.radar_history.clear()
        self.last_radar = None
        self.windows = self.confirmed = self.uncertain = self.packets = 0
        self.last_prob = 0.0
        self.last_motion_rel = 0.0
        self.last_activity = activity_mod.Activity(
            activity_mod.UNKNOWN, 0.0, getattr(self.activity_classifier, "kind", "heuristic")
        )
        self.csi_alert_until = 0.0
        self.started = time.monotonic()

    def close(self) -> None:
        self.source.close()
