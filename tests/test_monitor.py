"""The live monitor is the page a caregiver would actually watch.

These tests exist because the simulation page and the live page are different
entry points: a wording or wiring mistake in one is invisible in the other.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import config

PAGE = Path(__file__).resolve().parents[1] / "dashboard" / "monitor.py"


@pytest.fixture(autouse=True)
def isolated_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATASET_DIR", tmp_path)
    monkeypatch.setattr(config, "WINDOW_CSV", tmp_path / "windows.csv")
    monkeypatch.setattr(config, "EVENT_CSV", tmp_path / "events.csv")


def _run() -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=180)
    app.run()
    return app


def test_the_live_monitor_renders_without_an_exception():
    app = _run()
    assert not app.exception, [str(exc.value) for exc in app.exception]
    assert [title.value for title in app.title] == ["ShadowSense live monitor"]


def test_both_alert_toggles_and_the_test_button_are_present():
    app = _run()
    toggles = {toggle.label for toggle in app.toggle}
    assert {"Audible alert", "Remote notifications"} <= toggles
    assert "Send test alert" in {button.label for button in app.button}


def test_hardware_mode_offers_the_wifi_radar_option(monkeypatch):
    """A ceiling ESP32 sends radar over UDP, so Hardware mode must offer it."""
    monkeypatch.setattr("software.sources.available_ports", lambda: ["COM7"])
    app = _run()
    next(s for s in app.segmented_control if s.label == "Input").set_value("Hardware").run()
    assert not app.exception, [str(exc.value) for exc in app.exception]
    radar = next(s for s in app.selectbox if s.label == "Radar port")
    assert "Wi-Fi radar (UDP 5556)" in radar.options
    assert "COM7" in radar.options


def test_the_test_button_calls_the_shared_notification_path(monkeypatch):
    calls: list[str] = []

    def fake_test(timestamp=None, **kwargs):
        calls.append(timestamp or "now")
        return {"windows": True, "telegram": True}

    monkeypatch.setattr("software.notifications.send_test_alert", fake_test)
    monkeypatch.setattr("software.notifications.telegram_configured", lambda: True)
    app = _run()
    next(button for button in app.button if button.label == "Send test alert").click().run()
    assert calls, "the sidebar button did not reach send_test_alert"
    assert app.session_state["board_test_until"] > 0
    assert not app.exception


def test_a_remote_viewer_gets_the_live_view_without_any_controls(monkeypatch):
    """A phone or tunnel visitor must not be able to change the host's session."""
    _run()  # the laptop (operator) opens the page first and starts the shared engine
    monkeypatch.setattr("software.remote.is_operator", lambda headers: False)

    app = AppTest.from_file(str(PAGE), default_timeout=180)
    app.run()
    assert not app.exception, [str(exc.value) for exc in app.exception]
    assert [title.value for title in app.title] == ["ShadowSense live monitor"]
    assert not app.toggle, "a viewer must not see the alert/recording toggles"
    assert not app.slider, "a viewer must not see the fusion sliders"
    labels = {button.label for button in app.button}
    assert "Send test alert" not in labels
    assert "Reset session" not in labels
    assert labels <= {"Acknowledge alert"}, "a viewer must not get operator buttons"
    text = " ".join(markdown.value for markdown in app.markdown)
    assert "Read-only live view" in text
    # the shared engine is shown, so the viewer sees the host's live metrics
    assert app.metric, "the viewer should see the host's live metrics"
