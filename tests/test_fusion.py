"""The 2x2 decision table is the project's core claim, so it is tested
explicitly rather than inferred from a demo run.

    CSI fall-like + radar fall  -> candidate, then confirmed once still
    CSI fall-like + no radar    -> uncertain
    normal        + radar fall  -> uncertain
    normal        + normal      -> normal
"""

from __future__ import annotations

import config
from software.fusion import Evidence, FusionEngine, State

STILL = 1.0  # motion_rel below IMMOBILE_RATIO


def _ev(
    *,
    csi: bool,
    radar: bool,
    radar_available: bool = True,
    motion_rel: float = STILL,
) -> Evidence:
    return Evidence(
        csi_prob=0.9 if csi else 0.05,
        csi_fall=csi,
        radar_fall=radar,
        radar_presence=True,
        radar_available=radar_available,
        motion=0.01,
        motion_rel=motion_rel,
    )


def test_agreement_becomes_candidate_then_confirmed():
    engine = FusionEngine(confirm_sec=2.0)

    first = engine.update(10.0, _ev(csi=True, radar=True))
    assert first is not None and first.state is State.CANDIDATE

    # Too early: agreement alone must not confirm.
    assert engine.update(11.0, _ev(csi=True, radar=True)) is None

    confirmed = engine.update(12.0, _ev(csi=True, radar=True))
    assert confirmed is not None
    assert confirmed.state is State.CONFIRMED
    assert confirmed.latency_s == 2.0


def test_confirmation_waits_for_stillness():
    engine = FusionEngine(confirm_sec=2.0, immobile_ratio=1.5)
    engine.update(0.0, _ev(csi=True, radar=True))
    # Still moving violently: both sensors agree but the person is not down yet.
    assert engine.update(3.0, _ev(csi=True, radar=True, motion_rel=9.0)) is None
    moved = engine.update(4.0, _ev(csi=True, radar=True, motion_rel=0.5))
    assert moved is not None and moved.state is State.CONFIRMED


def test_csi_only_disagreement_escalates():
    engine = FusionEngine()
    decision = engine.update(0.0, _ev(csi=True, radar=False))
    assert decision is not None
    assert decision.state is State.UNCERTAIN
    assert "radar does not" in decision.reason


def test_radar_only_disagreement_escalates():
    engine = FusionEngine()
    decision = engine.update(0.0, _ev(csi=False, radar=True))
    assert decision is not None
    assert decision.state is State.UNCERTAIN
    assert "radar reports" in decision.reason


def test_quiet_room_stays_quiet():
    engine = FusionEngine()
    assert engine.update(0.0, _ev(csi=False, radar=False)) is None
    assert engine.state is State.NORMAL


def test_escalations_are_rate_limited():
    engine = FusionEngine()
    assert engine.update(0.0, _ev(csi=True, radar=False)) is not None
    # Same disagreement, one second later: do not spam the log.
    assert engine.update(1.0, _ev(csi=True, radar=False)) is None
    # After the cooldown it may speak again.
    later = config.UNCERTAIN_COOLDOWN_SEC + 0.1
    assert engine.update(later, _ev(csi=True, radar=False)) is not None


def test_candidate_that_never_gets_corroborated_times_out_to_uncertain():
    engine = FusionEngine(confirm_sec=2.0, timeout_sec=5.0)
    engine.update(0.0, _ev(csi=True, radar=True))
    # Radar stops agreeing but CSI keeps firing: neither confirm nor forget.
    assert engine.update(1.0, _ev(csi=True, radar=False)) is None
    timed_out = engine.update(6.0, _ev(csi=True, radar=False))
    assert timed_out is not None
    assert timed_out.state is State.UNCERTAIN
    assert "timed out" in timed_out.reason


def test_confirmed_alert_does_not_flap_back_to_candidate():
    engine = FusionEngine(confirm_sec=1.0)
    engine.update(0.0, _ev(csi=True, radar=True))
    engine.update(2.0, _ev(csi=True, radar=True))
    assert engine.state is State.CONFIRMED
    # Further assertions of the same fall must stay silent, not re-alert.
    assert engine.update(3.0, _ev(csi=True, radar=True)) is None
    assert engine.state is State.CONFIRMED


def test_alert_clears_when_both_sensors_return_to_normal():
    engine = FusionEngine()
    engine.update(0.0, _ev(csi=True, radar=False))
    cleared = engine.update(20.0, _ev(csi=False, radar=False))
    assert cleared is not None and cleared.state is State.NORMAL


def test_missing_radar_degrades_to_csi_only_and_says_so():
    engine = FusionEngine(confirm_sec=2.0)
    first = engine.update(0.0, _ev(csi=True, radar=False, radar_available=False))
    assert first is not None and first.state is State.CANDIDATE
    assert "no radar" in first.reason

    second = engine.update(2.0, _ev(csi=True, radar=False, radar_available=False))
    assert second is not None and second.state is State.CONFIRMED


def test_no_radar_and_no_csi_never_confirms():
    engine = FusionEngine()
    for t in range(0, 60):
        assert engine.update(float(t), _ev(csi=False, radar=False, radar_available=False)) is None
    assert engine.state is State.NORMAL
