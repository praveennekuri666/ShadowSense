"""Train a classifier from labelled windows.

Two tasks, one script:

    # binary fall classifier (existing)
    python -m software.train --csv dataset/labelled_windows.csv

    # activity classifier with an empty-room class (PRD section 11)
    python -m software.train --task activity --csv dataset/labelled_windows.csv

Input columns: `software.features.FEATURE_NAMES`, plus `label` (1 = fall) for
the fall task or `activity` (walking | sitting | standing | lying | bending |
falling) for the activity task. `session` is strongly recommended.

Read this before trusting any number it prints:

* Windows overlap, so a random row split leaks the same event into train and
  test. If the CSV has a `session` column this script splits by session and
  refuses to report metrics without it unless you pass --allow-leaky-split.
* `source` must be `hardware`. Rows marked `simulated` are rejected by default:
  a model fitted to the simulator's own waveform proves nothing.
* Fewer than ~200 windows or only one class is not a model, it is a
  demonstration. The script says so.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

import config
from software.activity import ACTIVITIES
from software.features import FEATURE_NAMES


def main() -> int:
    parser = argparse.ArgumentParser(description="Train a ShadowSense classifier")
    parser.add_argument("--task", choices=("fall", "activity"), default="fall")
    parser.add_argument("--csv", type=Path, default=config.WINDOW_CSV)
    parser.add_argument("--out", type=Path, default=None, help="model path")
    parser.add_argument("--label-col", default=None)
    parser.add_argument("--group-col", default="session")
    parser.add_argument(
        "--allow-synthetic",
        action="store_true",
        help="permit rows whose source is 'simulated' (demo only, never report it)",
    )
    parser.add_argument(
        "--allow-leaky-split",
        action="store_true",
        help="random row split when no session column exists (inflates metrics)",
    )
    args = parser.parse_args()

    is_activity = args.task == "activity"
    label_col = args.label_col or ("activity" if is_activity else "label")
    out = args.out or (config.ACTIVITY_MODEL_PATH if is_activity else config.MODEL_PATH)

    if not args.csv.exists():
        print(f"no such file: {args.csv}", file=sys.stderr)
        return 2

    df = pd.read_csv(args.csv)
    missing = [c for c in FEATURE_NAMES + [label_col] if c not in df.columns]
    if missing:
        print(f"missing columns: {', '.join(missing)}", file=sys.stderr)
        return 2

    if "source" in df.columns and not args.allow_synthetic:
        bad = (df["source"] == "simulated").sum()
        if bad:
            print(
                f"{bad} simulated rows present. Re-run with --allow-synthetic for a "
                "demo model, or record real data.",
                file=sys.stderr,
            )
            return 2

    df = df.dropna(subset=FEATURE_NAMES + [label_col])
    X = df[FEATURE_NAMES].to_numpy(dtype=np.float64)

    if is_activity:
        y = df[label_col].astype(str).str.strip().str.lower().to_numpy()
        unknown = sorted(set(y) - set(ACTIVITIES))
        if unknown:
            print(
                f"unknown activity labels: {', '.join(unknown)}. "
                f"Allowed: {', '.join(ACTIVITIES)}",
                file=sys.stderr,
            )
            return 2
        present = [a for a in ACTIVITIES if a in set(y)]
        if len(present) < 2:
            print("only one activity present; nothing to learn", file=sys.stderr)
            return 2
        if len(present) < len(ACTIVITIES):
            print(
                f"warning: {len(present)}/6 activities present "
                f"({', '.join(present)}). The model cannot predict classes it "
                "has never seen.",
                file=sys.stderr,
            )
        print(f"activities present: {', '.join(present)}")
    else:
        y = df[label_col].to_numpy(dtype=int)
        if len(np.unique(y)) < 2:
            print("only one class present; nothing to learn", file=sys.stderr)
            return 2

    if len(df) < 200:
        print(
            f"warning: {len(df)} windows. Treat the metrics as a smoke test, "
            "not an evaluation.",
            file=sys.stderr,
        )

    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import classification_report, confusion_matrix

    groups = df[args.group_col].to_numpy() if args.group_col in df.columns else None
    if groups is not None:
        from sklearn.model_selection import GroupShuffleSplit

        splitter = GroupShuffleSplit(n_splits=1, test_size=0.3, random_state=0)
        train_idx, test_idx = next(splitter.split(X, y, groups))
    else:
        if not args.allow_leaky_split:
            print(
                f"no '{args.group_col}' column: an overlapping-window random split "
                "would leak. Pass --allow-leaky-split to continue anyway.",
                file=sys.stderr,
            )
            return 2
        from sklearn.model_selection import train_test_split

        train_idx, test_idx = train_test_split(
            np.arange(len(y)), test_size=0.3, random_state=0, stratify=y
        )

    model = RandomForestClassifier(
        n_estimators=300, class_weight="balanced", random_state=0, n_jobs=-1
    )
    model.fit(X[train_idx], y[train_idx])
    pred = model.predict(X[test_idx])

    if is_activity:
        labels = [a for a in ACTIVITIES if a in set(y)]
        print(classification_report(y[test_idx], pred, labels=labels, digits=3, zero_division=0))
        print("confusion matrix (rows=true, cols=pred):")
        print(confusion_matrix(y[test_idx], pred, labels=labels))
    else:
        print(classification_report(y[test_idx], pred, digits=3, zero_division=0))
        print("confusion matrix (rows=true, cols=pred):")
        print(confusion_matrix(y[test_idx], pred, labels=[0, 1]))

    out.parent.mkdir(parents=True, exist_ok=True)
    import joblib

    joblib.dump(
        {
            "task": args.task,
            "model": model,
            "feature_names": FEATURE_NAMES,
            "trained_on": str(args.csv),
            "rows": int(len(df)),
            "test_rows": int(len(test_idx)),
            "split": "group" if groups is not None else "random-row (leaky)",
            "classes": [str(c) for c in model.classes_]
            if is_activity
            else model.classes_.tolist(),
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
        out,
    )
    print(f"saved -> {out}")

    metrics = {
        "task": args.task,
        "rows": int(len(df)),
        "features": FEATURE_NAMES,
        "split": "group" if groups is not None else "random-row (leaky)",
        "report": classification_report(
            y[test_idx], pred, digits=3, zero_division=0, output_dict=True
        ),
    }
    metrics_path = out.with_suffix(".metrics.json")
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"metrics -> {metrics_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
