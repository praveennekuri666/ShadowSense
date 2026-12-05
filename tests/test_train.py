"""The activity training path has to work before any real data exists.

A seven-class model is only honest if the script refuses unknown labels, keeps
sessions apart, and records which task it was trained for.
"""

from __future__ import annotations

import sys

import joblib
import numpy as np
import pandas as pd
import pytest

from software.activity import ACTIVITIES
from software.features import FEATURE_NAMES
from software import train


def _write_csv(path, activities=ACTIVITIES, rows_per_class=40):
    rng = np.random.default_rng(0)
    records = []
    for index, activity in enumerate(activities):
        for n in range(rows_per_class):
            row = {name: float(rng.standard_normal()) for name in FEATURE_NAMES}
            row["amp_std"] = 0.2 * index + 0.01 * rng.standard_normal()
            row["motion"] = 0.05 * (index + 1) + 0.001 * rng.standard_normal()
            row["activity"] = activity
            row["label"] = 1 if activity == "falling" else 0
            row["session"] = "P1-D1-R1" if n % 2 == 0 else "P2-D2-R1"
            row["source"] = "hardware"
            records.append(row)
    pd.DataFrame(records).to_csv(path, index=False)
    return path


def _run(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["software.train", *argv])
    return train.main()


def test_trains_the_prd_activity_model(tmp_path, monkeypatch):
    csv = _write_csv(tmp_path / "windows.csv")
    out = tmp_path / "activity.joblib"

    assert _run(monkeypatch, ["--task", "activity", "--csv", str(csv), "--out", str(out)]) == 0

    bundle = joblib.load(out)
    assert bundle["task"] == "activity"
    assert set(bundle["classes"]) == set(ACTIVITIES)
    assert out.with_suffix(".metrics.json").exists()


def test_unknown_activity_label_is_rejected(tmp_path, monkeypatch):
    csv = _write_csv(tmp_path / "windows.csv", activities=("walking", "sprinting"))
    out = tmp_path / "activity.joblib"
    assert _run(monkeypatch, ["--task", "activity", "--csv", str(csv), "--out", str(out)]) == 2
    assert not out.exists()


def test_simulated_rows_are_refused_without_the_flag(tmp_path, monkeypatch):
    csv = _write_csv(tmp_path / "windows.csv")
    frame = pd.read_csv(csv)
    frame["source"] = "simulated"
    frame.to_csv(csv, index=False)
    out = tmp_path / "activity.joblib"
    assert _run(monkeypatch, ["--task", "activity", "--csv", str(csv), "--out", str(out)]) == 2
    assert not out.exists()


def test_the_fall_task_still_defaults_to_the_old_behaviour(tmp_path, monkeypatch):
    csv = _write_csv(tmp_path / "windows.csv")
    out = tmp_path / "csi_fall.joblib"
    assert _run(monkeypatch, ["--csv", str(csv), "--out", str(out)]) == 0
    bundle = joblib.load(out)
    assert bundle["task"] == "fall"
    assert set(bundle["classes"]) == {0, 1}
