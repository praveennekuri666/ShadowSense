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
    assert not app.exception
