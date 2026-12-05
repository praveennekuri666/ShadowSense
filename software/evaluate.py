"""Score ShadowSense decisions against a hand-written event sheet.

Typical use, after a session:

    python -m software.evaluate --labels dataset/labels.csv \
        --events hybrid=dataset/events.csv

Compare configurations on the same labels:

    python -m software.evaluate --labels dataset/labels.csv \
        --events csi_only=dataset/events_csi.csv \
        --events radar_only=dataset/events_radar.csv \
        --events hybrid=dataset/events_hybrid.csv

Labels CSV (one row per activity, in wall-clock time):

    session,start,end,activity,label
    P1-D1-R1,2026-11-20 10:01:00,2026-11-20 10:02:00,empty,0
    P1-D1-R1,2026-11-20 10:05:00,2026-11-20 10:05:05,walking,0
    P1-D1-R1,2026-11-20 10:09:00,2026-11-20 10:09:05,controlled_fall,1

`start` and `end` may be ISO strings or epoch seconds. Events must come from
`dataset/events.csv`, which carries `wall_ts` for exactly this reason: the
monotonic `ts` column is session-relative and cannot be matched to your notes.

Rules this script enforces:

* A fall is detected only if a `confirmed` decision lands between its start and
  `end + tolerance`. A confirmation before the event does not count.
* Every confirmation that matches no fall is a false alarm, including those
  during look-alike activities. That is the number a caregiver feels.
* `uncertain` is reported as escalations per hour, not as an error. It is the
  price of cross-checking, and it is the project's hypothesis that it buys fewer
  false alarms.
* Accuracy is never reported. Falls are rare, so accuracy rewards silence.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import sys
from pathlib import Path

import pandas as pd

import config

LABEL_COLUMNS = ["session", "start", "end", "activity", "label"]


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------
def _to_epoch(series: pd.Series) -> pd.Series:
    """Label timestamps -> POSIX seconds.

    Two traps, both hit during testing:

    * pandas 3 returns microsecond-resolution datetimes, so `astype("int64") /
      1e9` is wrong by 1000x. Subtract a Timedelta instead of assuming a unit.
    * A sheet is typed in *local* clock time, which is the same clock that
      writes `iso_time`. `wall_ts` is a POSIX timestamp (UTC). Parsing the
      sheet as if it were UTC would shift every label by the UTC offset -- 5.5
      hours in IST -- and every fall would silently go undetected.
    """
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float)
    stamps = pd.to_datetime(series, format="mixed")
    if stamps.dt.tz is None:
        local = datetime.datetime.now().astimezone().tzinfo
        stamps = stamps.dt.tz_localize(local)
    stamps = stamps.dt.tz_convert("UTC")
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    return ((stamps - epoch) / pd.Timedelta(seconds=1)).astype(float)


def load_labels(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    missing = [c for c in LABEL_COLUMNS if c not in frame.columns]
    if missing:
        raise SystemExit(
            f"{path}: missing columns {', '.join(missing)}. "
            f"Expected: {', '.join(LABEL_COLUMNS)}"
        )
    frame["start"] = _to_epoch(frame["start"])
    frame["end"] = _to_epoch(frame["end"])
    frame["label"] = frame["label"].astype(int)
    bad = frame[frame["end"] <= frame["start"]]
    if not bad.empty:
        raise SystemExit(f"{path}: {len(bad)} row(s) end before they start")
    return frame.sort_values(["session", "start"]).reset_index(drop=True)


def load_events(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    if frame.empty:
        raise SystemExit(f"{path}: no decisions recorded")
    if "wall_ts" in frame.columns and frame["wall_ts"].notna().any():
        frame["t"] = frame["wall_ts"].astype(float)
    elif "iso_time" in frame.columns:
        print(
            f"warning: {path.name} has no wall_ts; matching on second-resolution "
            "iso_time instead. Latencies may be off by up to 1 s.",
            file=sys.stderr,
        )
        frame["t"] = _to_epoch(frame["iso_time"])
    else:
        raise SystemExit(f"{path}: needs a wall_ts or iso_time column")
    frame["state"] = frame["state"].astype(str).str.lower()
    return frame.sort_values("t").reset_index(drop=True)


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------
def _hours(labels: pd.DataFrame) -> tuple[float, float]:
    """(annotated hours, fall-free hours) from the annotated spans."""
    total = 0.0
    fall = 0.0
    for _, group in labels.groupby("session"):
        total += max(0.0, group["end"].max() - group["start"].min())
        falling = group[group["label"] == 1]
        fall += (falling["end"] - falling["start"]).sum()
    return total / 3600.0, max(0.0, total - fall) / 3600.0


def score(name: str, events: pd.DataFrame, labels: pd.DataFrame, tolerance: float) -> dict:
    falls = labels[labels["label"] == 1].sort_values("start")
    confirms = events[events["state"] == "confirmed"].sort_values("t")
    escalations = events[events["state"] == "uncertain"]

    used: set[int] = set()
    latencies: list[float] = []
    detected = 0

    for _, fall in falls.iterrows():
        latest = fall["end"] + tolerance
        candidates = confirms[
            (confirms["t"] >= fall["start"]) & (confirms["t"] <= latest) & (~confirms.index.isin(used))
        ]
        if candidates.empty:
            continue
        first = candidates.iloc[0]
        used.add(candidates.index[0])
        detected += 1
        latencies.append(float(first["t"] - fall["start"]))

    false_alarms = [i for i in confirms.index if i not in used]
    total_hours, quiet_hours = _hours(labels)
    sensor_failures = 0
    if "radar_available" in events.columns:
        available = pd.to_numeric(events["radar_available"], errors="coerce").fillna(1)
        sensor_failures = int((available == 0).sum())

    latency_median = sorted(latencies)[len(latencies) // 2] if latencies else math.nan
    return {
        "config": name,
        "sessions": int(labels["session"].nunique()),
        "annotated_hours": round(total_hours, 3),
        "falls": int(len(falls)),
        "detected": detected,
        "missed_events": int(len(falls) - detected),
        "recall": detected / len(falls) if len(falls) else math.nan,
        "confirmations": int(len(confirms)),
        "false_alarms": len(false_alarms),
        "precision": detected / len(confirms) if len(confirms) else math.nan,
        "false_alarms_per_hour": (len(false_alarms) / quiet_hours) if quiet_hours > 0 else math.nan,
        "escalations": int(len(escalations)),
        "escalations_per_hour": (len(escalations) / total_hours) if total_hours > 0 else math.nan,
        "latency_median_s": None if math.isnan(latency_median) else round(latency_median, 2),
        "latency_min_s": round(min(latencies), 2) if latencies else None,
        "latency_max_s": round(max(latencies), 2) if latencies else None,
        "sensor_failures": sensor_failures,
    }


def _fmt(value) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        if math.isnan(value):
            return "n/a"
        return f"{value:.2f}"
    return str(value)


def main() -> int:
    parser = argparse.ArgumentParser(description="Score ShadowSense against labelled events")
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument(
        "--events",
        action="append",
        default=None,
        metavar="NAME=CSV",
        help="repeatable; defaults to hybrid=dataset/events.csv",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=10.0,
        help="seconds after a fall ends that still count as detection (default 10)",
    )
    parser.add_argument("--json", type=Path, default=None, help="write metrics here")
    args = parser.parse_args()

    if not args.labels.exists():
        print(f"no such labels file: {args.labels}", file=sys.stderr)
        return 2

    labels = load_labels(args.labels)
    specs = args.events or [f"hybrid={config.EVENT_CSV}"]
    results = []
    synthetic = False

    for spec in specs:
        if "=" not in spec:
            print(f"--events needs NAME=CSV, got {spec!r}", file=sys.stderr)
            return 2
        name, path_text = spec.split("=", 1)
        path = Path(path_text)
        if not path.exists():
            print(f"no such events file: {path}", file=sys.stderr)
            return 2
        events = load_events(path)
        if "source" in events.columns and (events["source"] == "simulated").any():
            synthetic = True
        results.append(score(name, events, labels, args.tolerance))

    table = pd.DataFrame(results)
    columns = [
        "config",
        "falls",
        "detected",
        "missed_events",
        "recall",
        "confirmations",
        "false_alarms",
        "precision",
        "false_alarms_per_hour",
        "escalations_per_hour",
        "latency_median_s",
        "sensor_failures",
    ]
    printable = table[columns].copy()
    for column in printable.columns:
        if column != "config":
            printable[column] = printable[column].map(_fmt)

    print()
    print(printable.to_string(index=False))
    print()
    print(f"sessions: {results[0]['sessions']}   annotated hours: {results[0]['annotated_hours']}")
    if synthetic:
        print(
            "\nWARNING: at least one file contains simulated rows. These numbers "
            "describe the simulator, not a person. Do not put them in a report."
        )
    print(
        "\nAccuracy is not reported on purpose: falls are rare, so a detector that "
        "stays silent scores well and is useless."
    )

    if args.json:
        payload = {"tolerance_s": args.tolerance, "synthetic": synthetic, "results": results}
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"metrics -> {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
