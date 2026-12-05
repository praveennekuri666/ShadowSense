"""CSV logging: one row per analysis window, one row per decision.

Files land in `dataset/` and are the raw material for training and for the
evaluation tables. `source` marks every row `simulated` or `hardware` so the
two can never be accidentally mixed in a report.
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path

import config
from software.features import FEATURE_NAMES

WINDOW_COLUMNS = [
    "ts",
    "wall_ts",
    "iso_time",
    "source",
    "csi_prob",
    "csi_fall",
    "activity",
    "activity_conf",
] + FEATURE_NAMES
EVENT_COLUMNS = [
    "ts",
    "wall_ts",
    "iso_time",
    "source",
    "state",
    "reason",
    "csi_prob",
    "csi_fall",
    "radar_fall",
    "radar_presence",
    "radar_available",
    "motion",
    "motion_rel",
    "latency_s",
]


class CsvLogger:
    def __init__(
        self,
        windows_path: Path | None = None,
        events_path: Path | None = None,
        source: str = config.SOURCE_MODE,
        enabled: bool = True,
        session: str = "",
    ) -> None:
        self.enabled = enabled
        self.source = source
        self.session = session or ""
        base = config.session_dir(self.session)

        # An explicitly given path wins, and the other file follows it into the
        # same folder. Without this, `CsvLogger(events_path=tmp/...)` would
        # still write windows.csv into dataset/ -- which is exactly how test
        # runs leaked into recorded data.
        if windows_path is not None:
            self.windows_path = Path(windows_path)
            events = Path(events_path) if events_path else self.windows_path.parent / config.EVENT_CSV.name
        else:
            events = Path(events_path) if events_path else base / config.EVENT_CSV.name
            self.windows_path = events.parent / config.WINDOW_CSV.name
        self.events_path = events
        self._ready = False
        self.rows_written = 0
        self.events_written = 0

    def _ensure(self) -> None:
        if self._ready or not self.enabled:
            return
        # Both parents, because a logger may be pointed at an arbitrary path.
        for path in (self.windows_path, self.events_path):
            path.parent.mkdir(parents=True, exist_ok=True)
        if not self.windows_path.exists():
            with self.windows_path.open("w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(WINDOW_COLUMNS)
        if not self.events_path.exists():
            with self.events_path.open("w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(EVENT_COLUMNS)
        self._ready = True

    def log_window(
        self,
        ts: float,
        features: dict[str, float],
        prob: float,
        csi_fall: bool,
        activity: str = "unknown",
        activity_conf: float = 0.0,
    ) -> None:
        if not self.enabled:
            return
        self._ensure()
        row = {
            "ts": round(ts, 3),
            "wall_ts": round(time.time(), 3),
            "iso_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "source": self.source,
            "csi_prob": round(prob, 4),
            "csi_fall": int(csi_fall),
            "activity": activity,
            "activity_conf": round(float(activity_conf), 4),
        }
        row.update({k: float(features[k]) for k in FEATURE_NAMES})
        with self.windows_path.open("a", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, fieldnames=WINDOW_COLUMNS).writerow(row)
        self.rows_written += 1

    def log_event(self, decision) -> None:
        if not self.enabled:
            return
        self._ensure()
        row = decision.as_row()
        row["wall_ts"] = round(time.time(), 3)
        row["iso_time"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        row["source"] = self.source
        with self.events_path.open("a", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, fieldnames=EVENT_COLUMNS).writerow(
                {k: row.get(k, "") for k in EVENT_COLUMNS}
            )
        self.events_written += 1

    def write_session_metadata(self, **fields) -> Path | None:
        """Record what the session was, next to its CSVs.

        Section 12 of the PRD wants participant, room, sensor position and the
        software state attached to a recording. A CSV of numbers with no record
        of the room or the mount height cannot be reproduced later.
        """
        if not self.enabled or not self.session:
            return None

        path = self.events_path.parent / "session.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        run = {"source": self.source, **fields}
        document: dict = {}
        if path.exists():
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                document = {}
        if "runs" not in document:
            document = {"session": self.session, "runs": []}
        document["runs"].append(run)
        path.write_text(json.dumps(document, indent=2), encoding="utf-8")
        return path
