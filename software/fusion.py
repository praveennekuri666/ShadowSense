"""Cross-sensor decision logic.

Four outcomes, matching the project's design table:

    CSI fall-like   radar fall   -> CONFIRM (after the subject stays still)
    CSI fall-like   no fall      -> UNCERTAIN (ask a human to check)
    normal motion   radar fall   -> UNCERTAIN (one sensor may be faulty)
    normal motion   normal        -> NORMAL

Why "UNCERTAIN" instead of silently choosing one sensor: a missed fall is
worse than an extra check, so disagreement escalates to a person rather than
being averaged away. That is the hypothesis this project tests, not a proven
improvement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import config


class State(str, Enum):
    NORMAL = "normal"
    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    UNCERTAIN = "uncertain"


@dataclass
class Evidence:
    csi_prob: float
    csi_fall: bool
    radar_fall: bool
    radar_presence: bool
    radar_available: bool
    motion: float
    motion_rel: float


@dataclass
class Decision:
    ts: float
    state: State
    reason: str
    evidence: Evidence
    latency_s: float | None = None
    extra: dict = field(default_factory=dict)

    def as_row(self) -> dict:
        return {
            "ts": round(self.ts, 3),
            "state": self.state.value,
            "reason": self.reason,
            "csi_prob": round(self.evidence.csi_prob, 3),
            "csi_fall": int(self.evidence.csi_fall),
            "radar_fall": int(self.evidence.radar_fall),
            "radar_presence": int(self.evidence.radar_presence),
            "radar_available": int(self.evidence.radar_available),
            "motion": round(self.evidence.motion, 6),
            "motion_rel": round(self.evidence.motion_rel, 3),
            "latency_s": "" if self.latency_s is None else round(self.latency_s, 2),
        }


class FusionEngine:
    def __init__(
        self,
        confirm_sec: float = config.CONFIRM_SEC,
        timeout_sec: float = config.CANDIDATE_TIMEOUT_SEC,
        immobile_ratio: float = config.IMMOBILE_RATIO,
    ) -> None:
        self.confirm_sec = confirm_sec
        self.timeout_sec = timeout_sec
        self.immobile_ratio = immobile_ratio
        self.state = State.NORMAL
        self._since = 0.0
        self._last_uncertain = -1e9
        self.last_latency: float | None = None

    def reset(self) -> None:
        self.state = State.NORMAL
        self._since = 0.0
        self._last_uncertain = -1e9
        self.last_latency = None

    # -- internals ---------------------------------------------------------
    def _emit(
        self,
        ts: float,
        state: State,
        reason: str,
        ev: Evidence,
        latency: float | None = None,
    ) -> Decision:
        self.state = state
        if state is State.UNCERTAIN:
            self._last_uncertain = ts
        if latency is not None:
            self.last_latency = latency
        return Decision(ts=ts, state=state, reason=reason, evidence=ev, latency_s=latency)

    # -- public ------------------------------------------------------------
    def update(self, ts: float, ev: Evidence) -> Decision | None:
        if not ev.radar_available:
            return self._update_csi_only(ts, ev)

        csi, radar = ev.csi_fall, ev.radar_fall

        if self.state in (State.CANDIDATE, State.CONFIRMED):
            if csi and radar:
                if (
                    self.state is State.CANDIDATE
                    and ts - self._since >= self.confirm_sec
                    and ev.motion_rel <= self.immobile_ratio
                ):
                    return self._emit(
                        ts,
                        State.CONFIRMED,
                        "both sensors agree and the subject stopped moving",
                        ev,
                        latency=ts - self._since,
                    )
                return None
            if not csi and not radar:
                return self._emit(ts, State.NORMAL, "alert cleared: both sensors normal", ev)
            if self.state is State.CONFIRMED:
                return None
            if ts - self._since > self.timeout_sec:
                return self._emit(
                    ts, State.UNCERTAIN, "candidate timed out without corroboration", ev
                )
            return None

        if csi and radar:
            self.state = State.CANDIDATE
            self._since = ts
            return self._emit(
                ts, State.CANDIDATE, "motion signature and radar fall agree; confirming", ev
            )

        if csi != radar:
            if (
                self.state is not State.UNCERTAIN
                or ts - self._last_uncertain >= config.UNCERTAIN_COOLDOWN_SEC
            ):
                why = (
                    "CSI sees a fall but radar does not"
                    if csi
                    else "radar reports a fall but CSI motion is normal"
                )
                return self._emit(ts, State.UNCERTAIN, why, ev)
            return None

        if self.state is not State.NORMAL:
            return self._emit(ts, State.NORMAL, "both sensors normal", ev)
        return None

    def _update_csi_only(self, ts: float, ev: Evidence) -> Decision | None:
        """No radar frame: degrade to CSI-only and say so in the reason."""
        if ev.csi_fall:
            if self.state is State.CANDIDATE:
                if ts - self._since >= self.confirm_sec and ev.motion_rel <= self.immobile_ratio:
                    return self._emit(
                        ts,
                        State.CONFIRMED,
                        "CSI only (no radar): fall signature with immobility",
                        ev,
                        latency=ts - self._since,
                    )
                return None
            if self.state is not State.CONFIRMED:
                self.state = State.CANDIDATE
                self._since = ts
                return self._emit(
                    ts, State.CANDIDATE, "CSI only (no radar): fall signature; confirming", ev
                )
            return None

        if self.state in (State.CANDIDATE, State.CONFIRMED):
            return self._emit(ts, State.NORMAL, "CSI only (no radar): alert cleared", ev)
        return None
