"""The confirmation chime: it must be real audio, not an empty buffer.

`st.audio(autoplay=True)` fails silently if the bytes are malformed, so the WAV
container is checked rather than assumed.
"""

from __future__ import annotations

import io
import wave

import numpy as np

from software.alerts import board_alert_due, chime_due, chime_wav, notify_due


def _read(data: bytes) -> tuple[wave._wave_params, np.ndarray]:
    with wave.open(io.BytesIO(data), "rb") as handle:
        params = handle.getparams()
        samples = np.frombuffer(handle.readframes(params.nframes), dtype=np.int16)
    return params, samples


def test_chime_is_a_valid_mono_16bit_wav():
    params, samples = _read(chime_wav())
    assert params.nchannels == 1
    assert params.sampwidth == 2
    assert params.framerate == 16000
    assert params.nframes == 11200  # 0.7 s
    assert samples.size == params.nframes


def test_chime_is_audible_but_never_clips():
    _, samples = _read(chime_wav())
    peak = int(np.max(np.abs(samples)))
    assert peak > 0.2 * 32767, f"chime peak is only {peak}, too quiet to hear"
    assert peak <= 32767


def test_chime_starts_and_ends_near_silence():
    # A hard start is a click on laptop speakers; the fade is the fix.
    _, samples = _read(chime_wav())
    assert abs(int(samples[0])) < 500
    assert abs(int(samples[-1])) < 500


def test_bad_arguments_are_rejected():
    import pytest

    for bad in ({"seconds": 0}, {"rate": 0}, {"freq": -1}):
        with pytest.raises(ValueError):
            chime_wav(**bad)


def test_first_confirmation_chimes_immediately():
    state: dict = {}
    assert chime_due(10.0, state, now=100.0) is True
    assert state == {"alert_ts": 10.0, "alert_at": 100.0}


def test_the_same_confirmation_is_kept_visible_but_not_replayed():
    # The element must stay in the tree briefly, or removing it would let the
    # browser autoplay it again on every 500 ms rerun.
    state: dict = {}
    chime_due(10.0, state, now=100.0)
    assert chime_due(10.0, state, now=100.5) is True
    assert chime_due(10.0, state, now=101.4) is True


def test_the_old_confirmation_is_removed_after_the_hold():
    # Removing it is what allows the *next* fall to be a new element.
    state: dict = {}
    chime_due(10.0, state, now=100.0)
    assert chime_due(10.0, state, now=102.0) is False


def test_a_second_fall_chimes_again():
    state: dict = {}
    chime_due(10.0, state, now=100.0)
    assert chime_due(10.0, state, now=102.0) is False
    assert chime_due(50.0, state, now=200.0) is True
    assert state == {"alert_ts": 50.0, "alert_at": 200.0}


def test_no_confirmation_means_no_sound():
    state: dict = {}
    assert chime_due(None, state, now=100.0) is False
    assert state == {}


def test_remote_notification_fires_once_even_while_the_chime_is_held():
    # The chime stays visible for 1.5 s and returns True on every 500 ms tick;
    # a network call in that branch would send the same alert three times.
    state: dict = {}
    assert notify_due(10.0, state) is True
    assert notify_due(10.0, state) is False
    assert notify_due(10.0, state) is False


def test_a_new_fall_notifies_again():
    state: dict = {}
    assert notify_due(10.0, state) is True
    assert notify_due(50.0, state) is True


def test_no_confirmation_means_no_notification():
    state: dict = {}
    assert notify_due(None, state) is False
    assert state == {}


def _snapshot(state: str, synthetic: bool = False) -> dict:
    return {"state": state, "synthetic": synthetic}


def test_board_output_is_on_while_a_confirmed_alert_is_unacknowledged():
    assert board_alert_due(_snapshot("confirmed"), audio=True, acknowledged=False) is True


def test_board_output_stays_off_when_acknowledged_or_muted_or_not_confirmed():
    assert board_alert_due(_snapshot("confirmed"), audio=True, acknowledged=True) is False
    assert board_alert_due(_snapshot("confirmed"), audio=False, acknowledged=False) is False
    for state in ("normal", "candidate", "uncertain"):
        assert board_alert_due(_snapshot(state), audio=True, acknowledged=False) is False


def test_board_output_is_never_driven_by_a_simulation():
    snap = _snapshot("confirmed", synthetic=True)
    assert board_alert_due(snap, audio=True, acknowledged=False) is False
