# ShadowSense

Camera-free fall detection for a single room, built from two independent
sensing technologies:

* **Wi-Fi CSI** — two ESP32-S3 boards; one sends packets, one measures how the
  channel changes. No camera, works in the dark, sees through a thin wall.
* **60 GHz mmWave radar** — a DFRobot C1001 that reports presence and fall
  state over UART.

A fusion layer decides between **normal**, **confirming**, **confirmed** and
**check on this**. The claim under test is *not* "fusion is more accurate" — it
is "two dissimilar sensors can refuse to confirm each other's false alarms",
and that has to be measured before it is stated.

This is an engineering demonstrator. It is not a medical device and must not be
used as one.

## Status

| Part | State |
|---|---|
| Signal pipeline, fusion, logging, training script | working |
| Simulation interface (`dashboard/app.py`) | synthetic CSI screens, exact PRD layout |
| Live pipeline view (`dashboard/monitor.py`) | working; simulated or hardware source |
| Activity path: 7 classes incl empty room (heuristic + trained model) | working; reports `unknown` for posture until trained |
| Local alert + Windows toast + Telegram | chime tested; toast observed working; Telegram test delivered to a real chat; on-board buzzer intentionally not fitted |
| Evaluation script (`software/evaluate.py`) | working; verified on fixtures |
| Test suite (122 checks) | passing |
| Simulated end-to-end run (`run_sim.py`) | passing at 4x–40x speed |
| ESP32 firmware (4 sketches) | **compiles clean** — arduino-cli 1.6.0, esp32 core 3.3.12; not yet flashed |
| Hardware measurements | none yet; nothing purchased |

Versions, commands and the exact results behind the rows above are recorded in
`docs/verification.md`. A requirement-by-requirement audit of the 2.0 PRD,
including the gaps, is in `docs/prd-compliance.md`.

## Quick start

```powershell
.\.venv\Scripts\python.exe tools\verify.py      # tests + simulation, one command
.\.venv\Scripts\python.exe run_sim.py           # headless, one 62 s scenario
.\.venv\Scripts\python.exe run_sim.py --accel 8 # same, faster
.\.venv\Scripts\python.exe run_sim.py --accel 20 --deterministic  # same packets every run
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py     # synthetic demo interface
.\.venv\Scripts\python.exe -m streamlit run dashboard/monitor.py # live pipeline view

# score a session against your hand-labelled sheet
.\.venv\Scripts\python.exe -m software.evaluate --labels dataset/labels.csv `
    --events hybrid=dataset/events.csv

# check and test the alert channels (chime, Windows toast, Telegram)
.\.venv\Scripts\python.exe -m software.notifications --status
.\.venv\Scripts\python.exe -m software.notifications --discover
.\.venv\Scripts\python.exe -m software.notifications --test

# train the seven-class activity model once labelled windows exist
.\.venv\Scripts\python.exe -m software.train --task activity `
    --csv dataset/labelled_windows.csv
```

Remote alerts are optional. Windows toast needs no setup; Telegram needs a bot
token and a numeric chat ID (a phone number is not a chat ID). Steps and
troubleshooting: `docs/telegram-setup.md`.

`tools/verify.py --firmware` also compiles every sketch, if `arduino-cli` is
installed. It reports the firmware step as **skipped** rather than passed when
the toolchain is missing — a skip is honest, a fake pass is not. Use `--clean`
after an interrupted compile: a half-written object file makes the linker fail
with "file format not recognized", which looks like a code bug.

The DFRobot library is **not** in the Arduino library index. Install the
release zip (see `docs/wiring.md`), or `tools/verify.py --firmware` will report
the firmware step as skipped.

Full physical build, from components to first alert:
`docs/hardware-build-guide.md` — shopping list, radar/ESP32 pin map, power rules,
Arduino IDE and arduino-cli flashing, and the eight-step bring-up ladder.

Wiring at a glance, with the numbered wires in the order they go on:
`docs/connect-it.png` (vector source `docs/connect-it.svg`). The bench
simulation that mirrors this pin map runs in the Wokwi browser editor — see
`simulation/wokwi/README.md`.

The simulator is scripted: idle → walking → sitting → **fall** → bending
(a look-alike) → walking. A correct run confirms the fall once, escalates the
look-alikes, and never confirms during bending.

## Continuous verification

`.github/workflows/verify.yml` runs `python tools/verify.py` on every push and
pull request — 122 checks plus the scripted simulation — on `windows-latest`
with Python 3.13, the same OS the project ships to. Firmware compilation stays
manual (`tools/verify.py --firmware`) until the `arduino-cli` steps are pinned:
a skipped firmware step is honest, a fake pass is not.

The simulation step runs with `--deterministic`: a virtual clock advances
simulated time in fixed 0.05 s steps instead of reading the wall clock. Without
it, a busy machine can drift the poll interval past `CONFIRM_SEC` and fail the
same script that passed a minute earlier — a flaky gate is not a gate.

## Layout

```
ShadowSense/
├── config.py                 every tunable number, with units
├── run_sim.py                headless runner + pass/fail check
├── tools/verify.py           tests + simulation + optional firmware compile
├── tests/                    122 checks: protocol, windowizer, fusion, activity, alerts, logging, scoring
├── software/
│   ├── protocol.py           binary framing shared with the firmware
│   ├── sources.py            serial reader + scripted simulator
│   ├── signal_processing.py  filters, spectral features
│   ├── features.py           window → feature vector
│   ├── detector.py           CSI fall probability (heuristic or model)
│   ├── activity.py           seven-class activity labels (heuristic or model)
│   ├── fusion.py             cross-sensor decision state machine
│   ├── pipeline.py           windowizer + engine
│   ├── logger.py             CSV output, one folder per session
│   ├── alerts.py             generated confirmation chime (no asset file)
│   ├── notifications.py      Windows toast + Telegram, best effort
│   ├── synthetic_csi.py      demo generator + classifier for dashboard/app.py
│   ├── train.py              trains the fall or seven-class activity model
│   └── evaluate.py           scores decisions against a label sheet
├── dashboard/
│   ├── app.py                simulation interface (synthetic CSI screens)
│   └── monitor.py            live engine view for simulated or real sources
├── firmware/
│   ├── transmitter/          board A: softAP + UDP flood
│   ├── receiver/             board B: CSI only
│   ├── receiver_merged/      board B: CSI + radar, one USB cable (recommended)
│   └── radar_bridge/         radar on its own board
├── docs/                     BOM, wiring, roadmap, test protocol, alerts setup, verification, PRD compliance
├── simulation/wokwi/         circuit bench: diagram.json, sim firmware, log replay (synthetic, not data)
└── dataset/                  CSV output (git-ignored content)
```

`simulation/wokwi/` is the circuit-level bench: it runs board B's real pin map,
UART settings and `AA 55` framing in Wokwi, with synthetic CSI and scripted
radar standing in for the two things Wokwi cannot simulate. Its output is a
bench signal, never a measurement — see `simulation/wokwi/README.md`.

## The four decisions

| CSI fall-like | radar fall | result |
|---|---|---|
| yes | yes | **confirmed**, once the subject stops moving for `CONFIRM_SEC` |
| yes | no | **check on this** — a look-alike or a radar miss |
| no | yes | **check on this** — a possible radar fault |
| no | no | normal |

A missed fall is worse than an extra check, so disagreement escalates instead
of being averaged away.

## Rules this project follows

1. Simulated rows are written with `source=simulated` and rejected by the
   trainer unless you force it. Synthetic results never enter a report.
2. Windows overlap, so evaluation splits by session (participant + room + day).
   A random row split would leak and inflate every metric.
3. Every model reports precision, recall, false alarms per hour and latency —
   accuracy alone is meaningless for an event that almost never happens.
   `evaluate.py` prints those and nothing else.
4. A confirmation that lands *before* a scripted fall is a false alarm, not a
   detection. The scoring script enforces that so a latched alert cannot be
   counted twice.
5. The heuristic detector is a placeholder for bring-up, not a result.
6. Each recording session writes to `dataset/sessions/<label>/`, so two sessions
   cannot merge into one `events.csv` and get scored as one.
7. `tools/verify.py` is the definition of "it works". Nothing is reported as
   passing because it passed once on someone's machine.

## Next steps

`docs/roadmap.md` has the 3-week plan and its gates. The order is fixed and it
is not a preference:

1. **Order the C1001 and both ESP32-S3 boards today**, in one order. Nothing on
   this list can start before they arrive.
2. Compile-check the firmware while waiting: `tools\verify.py --firmware`.
3. Radar working first — it is the only sensor that reports a fall directly.
4. CSI second, with a hard cutoff. If it misses, ship radar-only and say so.
