"""Smoke tests for the simulation interface.

The page is generated data, but the controls and the promised honesty are real
requirements: the warning must be present, the default must be stopped, and a
fall alert must only appear for a falling window.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import config

APP = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"


@pytest.fixture(autouse=True)
def isolated_dataset(tmp_path, monkeypatch):
    # The simulation must never write into the folder that holds recordings.
    monkeypatch.setattr(config, "DATASET_DIR", tmp_path)
    monkeypatch.setattr(config, "WINDOW_CSV", tmp_path / "windows.csv")
    monkeypatch.setattr(config, "EVENT_CSV", tmp_path / "events.csv")


def _run() -> AppTest:
    app = AppTest.from_file(str(APP), default_timeout=180)
    app.run()
    return app


def test_dashboard_renders_without_an_exception():
    app = _run()
    assert not app.exception, [str(exc.value) for exc in app.exception]
    titles = [title.value for title in app.title]
    assert any("ShadowSense | Full Working Simulation" in title for title in titles)


def test_the_simulation_warning_is_impossible_to_miss():
    app = _run()
    text = " ".join(markdown.value for markdown in app.markdown)
    assert "SIMULATION ONLY" in text
    assert "not measured Wi-Fi CSI" in text
    assert "Not for medical or emergency use" in text


def test_the_controls_match_the_interface():
    app = _run()
    radios = {radio.label: radio for radio in app.radio}
    assert radios["Mode"].options == ["Manual activity", "Automatic sequence"]

    selects = {box.label: box for box in app.selectbox}
    assert selects["Activity"].value == "standing"

    sliders = {slider.label: slider for slider in app.slider}
    assert sliders["RF / room noise"].value == pytest.approx(0.04)
    assert sliders["Room multipath factor"].value == pytest.approx(1.0)
    assert sliders["Movement intensity"].value == pytest.approx(1.5)
    assert sliders["Update interval (ms)"].value == 1400

    labels = {button.label for button in app.button}
    assert {"▶ Start", "⏸ Stop", "Reset session"} <= labels


def test_the_system_starts_stopped_with_no_alert():
    app = _run()
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["System"] == "STOPPED"
    assert metrics["Latest prediction"] == "—"
    assert metrics["Confidence"] == "0.0%"
    assert metrics["Windows processed"] == "0"

    text = " ".join(markdown.value for markdown in app.markdown)
    assert "No active simulated alert" in text


def test_all_four_tabs_are_present():
    app = _run()
    assert [tab.label for tab in app.tabs] == [
        "Live sensing",
        "Model & validation",
        "Event history",
        "Hardware migration",
    ]


def test_start_generates_a_window_and_stop_halts_it():
    app = _run()
    start = next(button for button in app.button if button.label == "▶ Start")
    start.click().run()
    assert not app.exception
    assert app.session_state["running"] is True
    assert app.session_state["processed"] >= 1
    assert app.session_state["windows"]

    stop = next(button for button in app.button if button.label == "⏸ Stop")
    stop.click().run()
    assert app.session_state["running"] is False


def test_reset_clears_the_session():
    app = _run()
    next(button for button in app.button if button.label == "▶ Start").click().run()
    next(button for button in app.button if button.label == "Reset session").click().run()
    assert app.session_state["processed"] == 0
    assert app.session_state["windows"] == []
    assert app.session_state["alert"] is None
    assert app.session_state["running"] is False


def test_test_alert_raises_the_box_and_acknowledge_clears_it(monkeypatch):
    monkeypatch.setattr("software.notifications.send_test_alert", lambda *a, **k: {"windows": True})
    monkeypatch.setattr("software.notifications.telegram_configured", lambda: False)
    app = _run()
    next(button for button in app.button if button.label == "Test alert").click().run()
    assert not app.exception
    assert app.session_state["alert"] is not None
    assert "Acknowledge" in {button.label for button in app.button}
    assert app.session_state["test_result"] == {"windows": True}

    next(button for button in app.button if button.label == "Acknowledge").click().run()
    assert app.session_state["alert"] is None
    text = " ".join(markdown.value for markdown in app.markdown)
    assert "No active simulated alert" in text
