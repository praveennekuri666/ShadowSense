"""The evaluator is the only thing standing between "it beeped once" and a
number in a report, so its matching rules are tested rather than trusted.
"""

from __future__ import annotations

import datetime
import time

import pandas as pd
import pytest

from software.evaluate import _to_epoch, load_events, load_labels, score

LABELS = """session,start,end,activity,label
S1,995,1000,controlled_fall,1
S1,1010,1080,walking,0
S1,1090,1100,bending,0
"""

EVENTS = """wall_ts,iso_time,source,state,reason
1000.0,2026-11-20 10:00:00,hardware,confirmed,in the fall
1100.0,2026-11-20 10:01:40,hardware,confirmed,bending look-alike
1050.0,2026-11-20 10:00:50,hardware,uncertain,csi only
"""


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def session(tmp_path):
    labels = load_labels(_write(tmp_path, "labels.csv", LABELS))
    events = load_events(_write(tmp_path, "events.csv", EVENTS))
    return labels, events


def test_scores_the_known_fixture_exactly(session):
    labels, events = session
    result = score("hybrid", events, labels, tolerance=10.0)

    assert result["falls"] == 1
    assert result["detected"] == 1
    assert result["recall"] == 1.0
    assert result["confirmations"] == 2
    assert result["false_alarms"] == 1
    assert result["precision"] == 0.5
    assert result["latency_median_s"] == 5.0
    # 105 s annotated, 5 s of it falling -> 100 s quiet -> 1 FA / 0.0278 h
    assert result["false_alarms_per_hour"] == pytest.approx(36.0, abs=0.01)


def test_confirmation_before_the_fall_is_a_false_alarm_not_a_detection(tmp_path):
    labels = load_labels(_write(tmp_path, "l.csv", LABELS))
    early = load_events(
        _write(
            tmp_path,
            "e.csv",
            "wall_ts,iso_time,source,state,reason\n980.0,,hardware,confirmed,too early\n",
        )
    )
    result = score("early", early, labels, tolerance=10.0)
    assert result["detected"] == 0
    assert result["recall"] == 0.0
    assert result["false_alarms"] == 1
    assert result["precision"] == 0.0


def test_one_confirmation_cannot_cover_two_falls(tmp_path):
    labels = load_labels(
        _write(
            tmp_path,
            "l.csv",
            "session,start,end,activity,label\n"
            "S1,100,105,fall,1\n"
            "S1,110,115,fall,1\n",
        )
    )
    # A single latched alert inside the first fall must not also clear the second.
    events = load_events(
        _write(
            tmp_path,
            "e.csv",
            "wall_ts,iso_time,source,state,reason\n102.0,,hardware,confirmed,one alert\n",
        )
    )
    result = score("latched", events, labels, tolerance=10.0)
    assert result["detected"] == 1
    assert result["missed_events"] == 1
    assert result["recall"] == 0.5
    assert result["false_alarms"] == 0


def test_silent_detector_reports_no_precision_not_a_crash(tmp_path):
    labels = load_labels(_write(tmp_path, "l.csv", LABELS))
    events = load_events(
        _write(tmp_path, "e.csv", "wall_ts,iso_time,source,state,reason\n1.0,,hardware,normal,nothing\n")
    )
    result = score("silent", events, labels, tolerance=10.0)
    assert result["confirmations"] == 0
    assert result["detected"] == 0
    assert result["missed_events"] == 1
    assert result["precision"] != result["precision"]  # NaN, printed as n/a


def test_counts_decisions_made_without_radar(session):
    labels, events = session
    events = events.copy()
    events["radar_available"] = [0, 1, 0]
    result = score("degraded", events, labels, tolerance=10.0)
    # Sensor failure count is a count of decisions made while the radar was
    # stale, not a claim about why it was stale.
    assert result["sensor_failures"] == 2


def test_iso_labels_are_read_in_local_time():
    # regression: parsed as UTC this shifts every label by the UTC offset and
    # no fall is ever detected.
    wall = time.time()
    text = datetime.datetime.fromtimestamp(wall).strftime("%Y-%m-%d %H:%M:%S")
    parsed = _to_epoch(pd.Series([text])).iloc[0]
    assert abs(parsed - wall) < 2.0, f"label parsed {parsed - wall:+.0f}s away from wall_ts"


def test_iso_and_epoch_labels_agree():
    wall = 1_795_000_000.0
    text = datetime.datetime.fromtimestamp(wall).strftime("%Y-%m-%d %H:%M:%S")
    from_iso = _to_epoch(pd.Series([text])).iloc[0]
    from_num = _to_epoch(pd.Series([wall])).iloc[0]
    assert from_iso == pytest.approx(from_num, abs=1.0)


def test_labels_without_required_columns_are_rejected(tmp_path):
    bad = _write(tmp_path, "bad.csv", "session,start\nS1,1\n")
    with pytest.raises(SystemExit):
        load_labels(bad)


def test_reversed_span_is_rejected(tmp_path):
    bad = _write(
        tmp_path,
        "bad.csv",
        "session,start,end,activity,label\nS1,100,50,fall,1\n",
    )
    with pytest.raises(SystemExit):
        load_labels(bad)


def test_events_without_any_timestamp_are_rejected(tmp_path):
    bad = _write(tmp_path, "bad.csv", "source,state\nhardware,confirmed\n")
    with pytest.raises(SystemExit):
        load_events(bad)


def test_iso_time_fallback_warns_but_works(tmp_path, capsys):
    old = _write(
        tmp_path,
        "old.csv",
        "iso_time,source,state\n"
        f"{datetime.datetime.fromtimestamp(1000).strftime('%Y-%m-%d %H:%M:%S')},hardware,confirmed\n",
    )
    events = load_events(old)
    assert "warning" in capsys.readouterr().err.lower()
    assert len(events) == 1
