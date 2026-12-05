"""Logging has to keep sessions apart. Two sessions sharing one events.csv
would be scored as if they were a single recording, which silently corrupts
every metric in the report.
"""

from __future__ import annotations

import csv
import json

import config
from software.features import FEATURE_NAMES
from software.fusion import Decision, Evidence, State
from software.logger import EVENT_COLUMNS, WINDOW_COLUMNS, CsvLogger


def _decision() -> Decision:
    ev = Evidence(0.8, True, True, True, True, 0.02, 1.1)
    return Decision(ts=10.0, state=State.CONFIRMED, reason="test", evidence=ev, latency_s=2.0)


def test_session_label_creates_its_own_folder():
    path = config.session_dir("P1-D1-R1")
    assert path.name == "P1-D1-R1"
    assert path.parent.name == "sessions"


def test_empty_label_writes_outside_sessions():
    assert config.session_dir("") == config.DATASET_DIR


def test_unsafe_characters_cannot_escape_the_dataset_folder():
    path = config.session_dir("../../etc/passwd")
    assert path.parent == config.DATASET_DIR / "sessions"
    assert ".." not in path.name


def test_dotdot_alone_cannot_escape():
    # Path("sessions") / ".." would resolve to dataset/ itself.
    path = config.session_dir("..")
    assert path.parent == config.DATASET_DIR / "sessions"
    assert path.name != ".."


def test_two_sessions_do_not_share_a_file(tmp_path):
    a = CsvLogger(events_path=tmp_path / "a" / "events.csv", source="hardware", session="P1-D1-R1")
    b = CsvLogger(events_path=tmp_path / "b" / "events.csv", source="hardware", session="P2-D1-R1")
    a.log_event(_decision())
    b.log_event(_decision())
    assert a.events_path != b.events_path
    with a.events_path.open(encoding="utf-8") as fh:
        assert len(list(csv.DictReader(fh))) == 1


def test_logger_routes_by_session_label(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATASET_DIR", tmp_path)
    logger = CsvLogger(enabled=True, session="P9-D9-R9")
    logger.log_event(_decision())
    written = list(tmp_path.rglob("events.csv"))
    assert len(written) == 1
    assert written[0].parent.name == "P9-D9-R9"


def test_explicit_events_path_keeps_windows_beside_it(tmp_path):
    # Regression: windows.csv used to default to dataset/ even when the caller
    # asked for a different folder, so a test run wrote into recorded data.
    logger = CsvLogger(events_path=tmp_path / "events.csv", session="P1-D1-R1")
    logger.log_window(1.0, {name: 0.0 for name in FEATURE_NAMES}, 0.1, False)
    assert logger.windows_path == tmp_path / "windows.csv"
    assert logger.windows_path.exists()
    # Nothing was written anywhere else: the leak was a second file in dataset/.
    assert all(path.parent == tmp_path for path in tmp_path.iterdir())


def test_explicit_windows_path_keeps_events_beside_it(tmp_path):
    logger = CsvLogger(windows_path=tmp_path / "windows.csv", session="P1-D1-R1")
    assert logger.events_path == tmp_path / "events.csv"


def test_headers_match_the_declared_columns(tmp_path):
    logger = CsvLogger(events_path=tmp_path / "e.csv", session="")
    logger.log_event(_decision())
    logger.log_window(1.0, {name: 0.0 for name in FEATURE_NAMES}, 0.1, False)
    with (tmp_path / "e.csv").open(encoding="utf-8") as fh:
        assert next(csv.reader(fh)) == EVENT_COLUMNS
    with logger.windows_path.open(encoding="utf-8") as fh:
        assert next(csv.reader(fh)) == WINDOW_COLUMNS


def test_wall_ts_is_written_for_every_row(tmp_path):
    # evaluate.py matches notes to decisions on wall_ts; without it the
    # timestamps are session-relative and useless for scoring.
    logger = CsvLogger(events_path=tmp_path / "e.csv", session="")
    logger.log_event(_decision())
    with (tmp_path / "e.csv").open(encoding="utf-8") as fh:
        row = next(csv.DictReader(fh))
    assert row["wall_ts"] and float(row["wall_ts"]) > 1_600_000_000


def test_activity_is_recorded_with_every_window(tmp_path):
    logger = CsvLogger(events_path=tmp_path / "e.csv", session="")
    logger.log_window(
        1.0,
        {name: 0.0 for name in FEATURE_NAMES},
        0.8,
        True,
        activity="falling",
        activity_conf=0.82,
    )
    with logger.windows_path.open(encoding="utf-8") as fh:
        row = next(csv.DictReader(fh))
    assert row["activity"] == "falling"
    assert float(row["activity_conf"]) == 0.82


def test_session_metadata_records_what_the_recording_was(tmp_path):
    logger = CsvLogger(events_path=tmp_path / "events.csv", session="P1-D1-R1")
    path = logger.write_session_metadata(room="R1", radar_height_cm=270, started="2026-11-21")
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["session"] == "P1-D1-R1"
    assert document["runs"][0]["room"] == "R1"
    assert document["runs"][0]["radar_height_cm"] == 270


def test_metadata_needs_a_session_label(tmp_path):
    # An anonymous simulator run must not create a metadata file it cannot name.
    logger = CsvLogger(events_path=tmp_path / "events.csv", session="")
    assert logger.write_session_metadata(room="R1") is None
