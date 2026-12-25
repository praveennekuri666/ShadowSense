"""The audible confirmation tone.

Generated here rather than shipped as an audio asset: one less file to lose, and
it can be tested without starting Streamlit.
"""

from __future__ import annotations

import io
import platform
import wave

import numpy as np


def play_chime() -> bool:
    """Play the confirmation tone through the desktop speakers.

    Best effort, no dependencies: `winsound` plays the generated WAV straight
    from memory on Windows. Returns False elsewhere or on any failure; the
    caller still has the on-screen alert.
    """
    if platform.system() != "Windows":
        return False
    try:
        import winsound

        winsound.PlaySound(chime_wav(), winsound.SND_MEMORY)
        return True
    except Exception:  # noqa: BLE001 - an unreachable speaker must not crash an alarm
        return False


def chime_due(
    confirmed_ts: float | None, state: dict, now: float, hold: float = 1.5
) -> bool:
    """Decide whether the confirmation element should be on screen now.

    `state` is any mutable mapping (the dashboard passes `st.session_state`); it
    records the last confirmation heard and when it started. Returning True for
    a short `hold` window and then False matters: Streamlit does not replay an
    element that stays in the tree, so removing it is what lets the next fall
    chime again.
    """
    if confirmed_ts is None:
        return False
    if state.get("alert_ts") != confirmed_ts:
        state["alert_ts"] = confirmed_ts
        state["alert_at"] = now
    started = state.get("alert_at")
    return started is not None and 0.0 <= now - started <= hold


def notify_due(confirmed_ts: float | None, state: dict) -> bool:
    """True exactly once per confirmed event, unlike the chime's visible hold.

    The chime element lives on screen for `chime_due`'s hold window; putting a
    network call in that branch would send the same Telegram message several
    times. Remote notifications get their own latch.
    """
    if confirmed_ts is None:
        return False
    if state.get("notified_ts") == confirmed_ts:
        return False
    state["notified_ts"] = confirmed_ts
    return True


def board_alert_due(snapshot: dict, audio: bool, acknowledged: bool) -> bool:
    """Whether receiver board B's GPIO 6 red LED / buzzer should be on now.

    It mirrors the laptop's local alert, not the remote channels: on while a
    confirmed alert is live and unacknowledged, off once acknowledged or the
    state clears, off when the audible-alert toggle is off, and never driven by
    a simulated run. The host re-sends ON as a heartbeat; the firmware has its
    own timeout if the monitor stops.
    """
    if not audio or acknowledged or snapshot.get("synthetic"):
        return False
    return snapshot.get("state") == "confirmed"


def chime_wav(freq: float = 880.0, seconds: float = 0.7, rate: int = 16000) -> bytes:
    """A short two-tone chime as a mono 16-bit WAV.

    Two partials rather than a pure sine so it carries across a room, with a
    30 ms fade either end to avoid the click a hard start would add.
    """
    if seconds <= 0 or rate <= 0 or freq <= 0:
        raise ValueError("seconds, rate and freq must all be positive")

    t = np.linspace(0.0, seconds, int(rate * seconds), endpoint=False)
    tone = np.sin(2 * np.pi * freq * t) + 0.5 * np.sin(2 * np.pi * freq * 1.5 * t)
    fade_len = min(0.03, seconds / 4)
    fade = np.minimum(1.0, np.minimum(t / fade_len, (seconds - t) / fade_len))
    pcm = np.clip(0.4 * tone * fade, -1.0, 1.0)
    samples = (pcm * 32767).astype(np.int16)

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.tobytes())
    return buffer.getvalue()
