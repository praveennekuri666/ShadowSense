"""Central configuration for ShadowSense.

Every tunable number lives here so the CLI runner, the dashboard and the
evaluation scripts read the same values. Units are stated on each line.

Two rules that keep this project honest:
  * Numbers marked PLACEHOLDER are guesses until measured on hardware.
  * Nothing here may mix synthetic and real data; `SOURCE_MODE` decides.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATASET_DIR = ROOT / "dataset"
MODEL_DIR = DATASET_DIR / "models"
MODEL_PATH = MODEL_DIR / "csi_fall.joblib"
ACTIVITY_MODEL_PATH = MODEL_DIR / "activity.joblib"
WINDOW_CSV = DATASET_DIR / "windows.csv"
EVENT_CSV = DATASET_DIR / "events.csv"

# Label for the recording being made, e.g. "P1-D1-R1" (participant-day-room).
# When set, logging goes to dataset/sessions/<label>/ instead of dataset/.
# Leaving it empty is fine for simulator runs; for real sessions set it, or two
# sessions will append into one events.csv and get scored as if they were one.
SESSION_LABEL = ""

# Experiment metadata (PRD section 12). Set these when recording real data:
# the room identifier and the radar's measured mounting height in centimetres.
ROOM_ID = ""
RADAR_HEIGHT_CM = 0


def session_dir(label: str = "") -> Path:
    label = (label or "").strip()
    if not label:
        return DATASET_DIR
    # Only characters that cannot change the path: no separators, and no dots,
    # so a label of ".." cannot resolve above dataset/sessions/.
    safe = "".join(c if (c.isalnum() or c in "-_") else "_" for c in label)
    return DATASET_DIR / "sessions" / safe

# --------------------------------------------------------------------------
# Acquisition
# --------------------------------------------------------------------------
# 921600, not 115200: one CSI frame is ~140 bytes and we want ~100 per second.
SERIAL_BAUD = 921600
CSI_RATE_HZ = 100.0  # PLACEHOLDER: depends on the transmitter's packet rate
RADAR_RATE_HZ = 5.0
CSI_SUBCARRIERS = 64  # ESP32 HT20 CSI: 128 bytes -> 64 (imag, real) pairs
SERIAL_READ_TIMEOUT_S = 0.05
RADAR_STALE_S = 5.0  # treat radar as missing if no frame for this long

# --------------------------------------------------------------------------
# Windowing
# --------------------------------------------------------------------------
WINDOW_SEC = 2.0
WINDOW_STRIDE_SEC = 0.5
MIN_WINDOW_SAMPLES = 40  # a 2 s window at ~100 Hz holds ~200
WARMUP_WINDOWS = 8  # windows before any decision is allowed (baseline forming)

# --------------------------------------------------------------------------
# CSI feature / detector
# --------------------------------------------------------------------------
BAND_LOW_HZ = 0.5
BAND_HIGH_HZ = 10.0
FALL_SPIKE_RATIO = 2.5  # peak motion must exceed baseline by this factor
CSI_PROB_HIGH = 0.65  # "CSI says fall"
CSI_PROB_LOW = 0.40  # "CSI is not sure" (used for logging only)
CSI_ALERT_HOLD_S = 3.0  # keep the CSI alert latched after it fires
CSI_CLEAR_MOTION_RATIO = 3.0  # ...unless the subject starts moving this much
BASELINE_WINDOW = 120  # windows kept for the slow baseline (~60 s at 0.5 s)
BASELINE_SKIP = 8  # newest windows excluded from the baseline (~4 s)

# --------------------------------------------------------------------------
# Activity classification (seven classes; see software/activity.py)
# --------------------------------------------------------------------------
ACTIVITY_WALK_RATIO = 2.5  # motion/baseline above which walking is plausible
ACTIVITY_BEND_RATIO = 1.5  # ...and above which a bend/sit-down excursion shows
ACTIVITY_MIN_CONF = 0.45  # a model below this reports "unknown", not a guess

# --------------------------------------------------------------------------
# Fusion
# --------------------------------------------------------------------------
CONFIRM_SEC = 2.0  # candidate must hold this long before CONFIRMED
CANDIDATE_TIMEOUT_SEC = 10.0
IMMOBILE_RATIO = 1.5  # motion_rel below this counts as "not moving"
UNCERTAIN_COOLDOWN_SEC = 5.0  # rate-limit disagreement events

# --------------------------------------------------------------------------
# Runtime
# --------------------------------------------------------------------------
SOURCE_MODE = "simulated"  # "simulated" | "live"
SIM_ACCELERATION = 1.0  # >1 runs the scenario faster (for demos, not data)
LOG_WINDOWS = True  # write dataset/windows.csv
