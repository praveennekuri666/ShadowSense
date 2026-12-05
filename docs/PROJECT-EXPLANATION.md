# ShadowSense — full project explanation

> Camera-free fall detection for a single room, built from two dissimilar
> sensors: Wi-Fi CSI and 60 GHz mmWave radar.
>
> **Status:** the software is complete and verified; the hardware is specified,
> documented and compile-checked, but **nothing has been purchased, flashed or
> measured yet**. This document separates what is proven from what is planned.

---

## 1. The one-paragraph version

ShadowSense is an engineering demonstrator that tries to detect a fall in a
room without a camera. It uses two sensors that fail in different ways: a
DFRobot C1001 60 GHz mmWave radar, which reports presence and a fall state
directly, and a pair of ESP32-S3 boards that measure how Wi-Fi signals change
when a body moves through the room (Wi-Fi CSI). A Python pipeline turns both
streams into decisions. When both sensors see a fall, the system waits for the
person to stop moving and then confirms a **possible fall**. When they disagree,
it does not average them away — it escalates to **“check on this”**, because a
missed fall is worse than an extra check. The project’s claim under test is not
“fusion is more accurate”; it is “two dissimilar sensors can refuse to confirm
each other’s false alarms, and that can be measured.”

It is **not** a medical device, not a certified care alarm, and not a product.
It is a final-year-style engineering project with an unusually strict
verification culture.

---

## 2. The problem it addresses

Fall detection usually means one of three things:

1. **Wearables** — a pendant or watch with an accelerometer. Works only if the
   person wears it and keeps it charged.
2. **Cameras** — accurate but invasive, fail in the dark, and are unacceptable
   in bedrooms and bathrooms.
3. **Single-sensor radar or Wi-Fi** — convenient and privacy-preserving, but
   each has failure modes that look exactly like a quiet room.

ShadowSense explores the third category with a twist: instead of trying to make
one sensor perfect, use two sensors with **uncorrelated failure modes** and make
disagreement visible to a human.

The design bet:

> A radar false alarm is usually caused by moving cloth, a fan or a curtain.
> A CSI false alarm is usually caused by a look-alike motion such as sitting
> down quickly or bending. Those are different causes. If both sensors must
> agree before a confirmation, the false-alarm rate should drop — at the cost
> of more “please check” escalations.

That bet is the experiment. It has not been measured yet.

---

## 3. What ShadowSense is, and what it is not

### It is

- A **single-room** fall detector for one person at a time.
- **Camera-free** and **microphone-free**. The only audio is a generated alert
  chime on the laptop.
- **Local-first**: all processing happens on the laptop; the only outbound
  traffic is an optional Telegram alert.
- A **hybrid** system: radar gives a direct fall signal, CSI gives a
  motion/impact signal, and a fusion state machine combines them.
- A **measurable** system: it logs every window and every decision, and ships
  a scoring script that reports recall, precision, false alarms per hour,
  escalations per hour and latency.
- An **honest** system: simulated data is labelled and refused by the trainer;
  a skipped firmware check is reported as skipped, not passed.

### It is not

- A medical device, a diagnosis, or a substitute for a caregiver.
- A multi-person tracker. One person, one room.
- A camera-based system, even though the dashboard looks like one.
- A finished hardware product. No board has been flashed.
- A claim that Wi-Fi CSI alone can recognise posture. The heuristic explicitly
  says `unknown` for sitting, standing, lying and empty room.

---

## 4. System architecture

```
                        ROOM
   ┌──────────────────────────────────────────────────────────┐
   │                                                          │
   │   Board A (ESP32-S3)                Board B (ESP32-S3)   │
   │   transmitter.ino                   receiver_merged.ino  │
   │   SoftAP + UDP flood                STA + promiscuous     │
   │   channel 6, 100 pkt/s              + CSI capture         │
   │        │                                  │               │
   │        │ 2.4 GHz Wi-Fi                   │ UART1           │
   │        └──────────────►                   │ 115200          │
   │                                     C1001 60 GHz radar    │
   │                                           │               │
   │                                           │ USB-C 921600  │
   └───────────────────────────────────────────┼───────────────┘
                                               ▼
                                   ┌───────────────────────┐
                                   │   Laptop (Python)     │
                                   │                       │
                                   │  protocol.py          │  frame decode + CRC
                                   │  sources.py           │  serial / simulator
                                   │  pipeline.py          │  windowizer + engine
                                   │  features.py          │  13-feature vector
                                   │  detector.py          │  CSI fall probability
                                   │  activity.py          │  7-class activity
                                   │  fusion.py            │  4-state decision
                                   │  logger.py            │  CSV + session.json
                                   │  alerts.py            │  chime
                                   │  notifications.py     │  toast + Telegram
                                   └───────────┬───────────┘
                                               │
                        ┌──────────────────────┼──────────────────────┐
                        ▼                      ▼                      ▼
                 dashboard/app.py      dashboard/monitor.py     CLI tools
                 synthetic demo        live engine view         run_sim.py
                 (never measured)      (sim or hardware)        evaluate.py
                                                                train.py
```

The important architectural rule: **the simulator and the hardware use the same
engine**. `dashboard/app.py` is a separate synthetic demonstration; the real
pipeline is `pipeline.Engine`, fed either by `Simulator` or `SerialSource`.
That means the code path exercised by `run_sim.py` is the code path that will
run on hardware, minus the serial reader.

---

## 5. The two sensors

### 5.1 Wi-Fi CSI (channel state information)

**What it measures.** Wi-Fi is a radio link. The received signal is the sum of
many paths: direct, reflected off walls, furniture and people. When a person
moves, the multipath pattern changes. CSI is the per-subcarrier amplitude and
phase of that channel — a fingerprint of the room’s radio geometry.

**Why it is useful.** It needs no camera, works in the dark, and can sense
through a thin wall or around a corner. It is also cheap: two ESP32-S3 boards
and no special sensor.

**How ShadowSense captures it.**

- **Board A — `firmware/transmitter/transmitter.ino`**
  - Runs a soft access point `ShadowSense-AP` on channel 6.
  - Broadcasts a 20-byte UDP packet to `192.168.4.255:5555` every 10 ms
    (≈100 packets/s).
  - Powered from a USB power bank, so the laptop only handles board B.
  - The payload is irrelevant; it only has to exist so there is a frame to
    measure.

- **Board B — `firmware/receiver/receiver.ino` or
  `firmware/receiver_merged/receiver_merged.ino`**
  - Joins board A’s AP as a station. It must stay associated or the radio
    leaves the channel.
  - Enables promiscuous mode and CSI capture.
  - The CSI callback runs in the Wi-Fi task: it copies the frame into a
    FreeRTOS queue and returns immediately. It never blocks and never prints.
  - A separate loop drains the queue and writes framed CSI packets to USB at
    921600 baud.
  - The merged sketch also reads the radar on UART1 and writes radar frames to
    the same USB cable. The host routes by frame type, so the dashboard uses
    `Radar port = none`.

**The physical setup matters.**

- Boards 2–3 m apart, both at 1.2–1.5 m height, clear line of sight.
- The person walks **across the line between the boards**, not behind one.
  The sensing zone is the Fresnel ellipsoid around that line.
- Both boards must stay still during a session. Moving a board changes the
  channel and invalidates the recording.
- Stay on one channel. Changing channel mid-run invalidates the dataset.

**What CSI is good at.** Detecting motion, impacts, periodicity and gross
changes in the channel. A fall produces a large, sudden disturbance followed
by stillness.

**What CSI is bad at.** Static posture. Sitting, standing, lying and an empty
room can look similar in a 2-second amplitude window. This is why the
heuristic activity classifier refuses to guess those classes.

### 5.2 60 GHz mmWave radar (DFRobot C1001 / SEN0623)

**What it measures.** A 60 GHz radar sends a chirp and measures the reflection.
It can detect presence, micro-motion (breathing), gross motion and, in fall
mode, a fall event. It is a finished sensor with its own firmware; there is no
code to install on the radar.

**How ShadowSense reads it.**

- The C1001 connects over UART at 115200 8N1.
- In the recommended build it shares board B:
  - `C1001 VIN → board B 5V` (never 3V3)
  - `C1001 GND → board B GND`
  - `C1001 TX → GPIO 4` (UART1 RX)
  - `C1001 RX → GPIO 5` (UART1 TX)
- The firmware calls the verified `DFRobot_HumanDetection` V1.0 API:
  - `radar.begin()`
  - `radar.configWorkMode(radar.eFallingMode)` — **required**; without it
    `eFallState` is meaningless
  - `radar.dmInstallHeight(cm)`
  - `radar.dmHumanData(radar.eExistence)` — presence
  - `radar.dmHumanData(radar.eMotion)` — motion 0–255
  - `radar.getFallData(radar.eFallState)` — fall asserted
- It samples at 5 Hz and emits a radar frame with `presence`, `fall`, `motion`.

**Mounting is not optional.** DFRobot’s fall mode assumes an **overhead mount
facing straight down**. Their functional test used 2.7 m and reported roughly a
4 m detection diameter — not the 11 m headline figure, which refers to motion
detection. The measured height must be written into `INSTALL_HEIGHT_CM` and
into the test log. A mismatch mis-calibrates fall decisions.

**What the radar is good at.** A direct fall output. This is the only sensor in
the build that reports “fall” as a first-class state.

**What the radar is bad at.** Moving cloth, fans, curtains and swinging cables
are classic false triggers. It also sees only what is inside its cone.

### 5.3 Why these two together

| Failure mode | CSI | Radar |
|---|---|---|
| Works in the dark | yes | yes |
| Needs a camera | no | no |
| Direct fall output | no | yes |
| Sees through a thin wall | yes | no |
| Sensitive to moving cloth | moderate | high |
| Sensitive to look-alike motion | high | moderate |
| Static posture | poor | presence only |

The failures are not identical, which is the whole point. The fusion layer is
designed around that difference.

---

## 6. The wire protocol

Both firmware and host share one binary framing, defined in
`software/protocol.py` and mirrored in every sketch.

```
[0xAA 0x55] [type u8] [seq u16] [length u16] [payload ...] [crc16 u16]
```

- Little endian.
- CRC-16/CCITT-FALSE (poly `0x1021`, init `0xFFFF`) over `type..payload`.
- `MAX_PAYLOAD = 1024`.

Payloads:

| Type | Value | Payload |
|---|---|---|
| CSI | `0x01` | `<I b b B>`: `ts_ms u32`, `rssi i8`, `noise_floor i8`, `nsubs u8`, then `nsubs × (imag i8, real i8)` |
| RADAR | `0x02` | `<I B B B>`: `ts_ms u32`, `presence u8`, `fall u8`, `motion u8` |
| STATUS | `0x03` | ASCII text, e.g. `b"csi ready nsubs=64"` |

The decoder is incremental: it accepts arbitrary chunks, resynchronises on the
sync word, rejects bad lengths, and counts CRC errors. That matters because
serial reads split frames at arbitrary byte boundaries.

---

## 7. The host pipeline

### 7.1 Data sources

`software/sources.py` exposes one interface with two implementations:

- **`Simulator`** — produces CSI at ~100 Hz and radar at ~5 Hz on a wall-clock
  schedule. Every packet is stamped `synthetic=True`. The script is:
  idle → walking → sitting → idle → **fall** → idle → **bending** →
  idle → walking → idle (62 s total). The bend is a deliberate look-alike.
- **`SerialSource`** — opens one or two serial ports in background threads,
  decodes frames, and pushes packets into a queue. It records port errors so
  the dashboard can show them.

Both are indistinguishable to the engine except for the `synthetic` flag.

### 7.2 Windowing

`Windowizer` groups CSI packets into overlapping windows:

- Window length: **2.0 s**
- Stride: **0.5 s**
- Minimum samples: **40** (a 2 s window at 100 Hz holds ~200)
- Buffer cap: ~20 s, so a stalled consumer cannot grow memory without bound.

Windows are emitted on a fixed time grid. If the stream pauses for more than
10 strides, the grid resynchronises to the newest data instead of replaying
thousands of empty slots. Sparse stretches (dropped packets) are skipped
rather than turned into fake windows.

### 7.3 Features

`software/features.py` turns one window into a fixed 13-value vector. This list
is a contract between training, the detector and the CSV logger: change it and
you must retrain.

| Feature | Meaning |
|---|---|
| `motion` | RMS of the band-passed motion trace (0.5–10 Hz) |
| `motion_std` | Std of the first difference of the filtered trace |
| `motion_zcr` | Zero-crossing rate of the filtered trace |
| `amp_mean` | Mean per-subcarrier amplitude |
| `amp_std` | Std of all amplitudes |
| `subcarrier_spread` | Std/mean of the mean subcarrier profile |
| `rssi_mean` | Mean RSSI |
| `rssi_std` | Std RSSI |
| `peak_hz` | Peak Doppler frequency in the motion band |
| `band_ratio` | Fraction of power in 0.5–8 Hz |
| `entropy` | Normalised spectral entropy |
| `fs` | Effective sample rate |
| `n_samples` | Samples in the window |

Before feature extraction:

- Collapse the (time × subcarrier) block to one trace by averaging subcarriers.
- Apply a **Hampel filter** to remove isolated spikes (dropped packets, AGC
  changes).
- Remove the mean.
- Apply a 3rd-order Butterworth **band-pass 0.5–10 Hz**, safe at the Nyquist
  edge for short windows.

Movement is the **RMS of the band-passed trace**, not a first difference, so it
does not scale with sample rate and baselines stay comparable.

### 7.4 The room baseline

A fall is not “a lot of motion” in absolute terms; it is “a lot of motion
relative to this room.” The engine keeps a slow baseline:

- Last 120 windows (~60 s at 0.5 s stride).
- The newest 8 windows (~4 s) are excluded, so the current event cannot raise
  its own baseline.
- Baseline = median of that history.
- `motion_rel = motion / baseline`.

The first 8 windows are warm-up: no decisions are emitted until a baseline
exists.

### 7.5 CSI fall probability

`software/detector.py` has two implementations behind one interface.

**`HeuristicDetector`** — the default until labelled data exists.

- Takes the recent motion history.
- Computes `peak = max(last 6 windows)` (~3 s) and `current`.
- `spike = peak / baseline`.
- `still = current <= 2 × baseline`.
- `drop = 1 − current/peak`, but only when `still`.
- `spike_term = clip01((spike − 2.5) / (2 × 2.5))`.
- `probability = clip01(0.35 × spike_term + 0.65 × drop)`.

The shape encodes the physical signature: **a spike followed by stillness**.
A graceful sit-down also decays, so the drop only counts once the room is
quiet again. The heuristic is explicitly a placeholder, not a result.

**`ModelDetector`** — loads a scikit-learn bundle from
`dataset/models/csi_fall.joblib` once `software/train.py` has produced one.
If the model is missing or broken, the engine silently falls back to the
heuristic rather than crashing.

**Alert latching.** If `prob >= 0.65`, the CSI alert is held for 3 s
(`CSI_ALERT_HOLD_S`), so a brief drop between windows cannot cancel it. It is
released immediately if `motion_rel > 3.0`, i.e. the person is clearly moving
again.

### 7.6 Activity classification

`software/activity.py` defines the PRD’s seven labels:

`walking`, `sitting`, `standing`, `lying`, `bending`, `falling`, `empty`.

Two implementations:

- **`HeuristicActivity`** — the default. It only claims what one CSI link can
  honestly show:
  - `falling` if the CSI fall probability is high and the person is still.
  - `walking` if motion is high and the peak frequency is 0.8–3.5 Hz.
  - `bending` if motion is moderately high.
  - `unknown` for a still room.
- **`ActivityModel`** — a multiclass Random Forest trained by
  `software/train.py --task activity` on real, labelled windows. This is the
  only path to all seven labels. It reports `unknown` below 0.45 confidence.

Activity is **reported, not used as a trigger**. It is computed after the CSI
decision, so a “lying” label can never create a fall on its own. That is
deliberate: the PRD forbids treating lying as a fall, and a rule cannot see
posture through one CSI link.

### 7.7 Fusion — the four decisions

`software/fusion.py` is the heart of the project.

States:

| State | Meaning |
|---|---|
| `normal` | Nothing unusual. |
| `candidate` | Both sensors see a fall; waiting for stillness and `CONFIRM_SEC`. |
| `confirmed` | Criteria met. Displayed as **“Possible fall”**. |
| `uncertain` | Sensors disagree, or a candidate timed out. Displayed as **“Check on this”**. |

Decision table:

| CSI fall-like | Radar fall | Result |
|---|---|---|
| yes | yes | **candidate**, then **confirmed** after `CONFIRM_SEC` of agreement **and** the subject is still (`motion_rel <= 1.5`) |
| yes | no | **uncertain** — a look-alike or a radar miss |
| no | yes | **uncertain** — a possible radar fault |
| no | no | **normal** |

Key timings from `config.py`:

- `CONFIRM_SEC = 2.0` — agreement must hold this long.
- `CANDIDATE_TIMEOUT_SEC = 10.0` — a candidate that never gets corroboration
  becomes `uncertain`.
- `IMMOBILE_RATIO = 1.5` — below this relative motion, the person counts as
  “not moving”.
- `UNCERTAIN_COOLDOWN_SEC = 5.0` — rate-limits repeated disagreement events.

**Why escalate instead of average.** A missed fall is worse than an extra
check. If the sensors disagree, the system asks a human to look rather than
silently choosing one sensor. This is the project’s hypothesis, not a proven
improvement.

**Degraded operation.** If no radar frame arrives within `RADAR_STALE_S = 5 s`,
every decision records `radar_available=0` and the reason says “no radar”. The
engine degrades to CSI-only and **says so**; a CSI-only decision can never be
reported as hybrid. The radar sample used for a window is the newest frame at
or before the window timestamp, not “whatever arrived last” — important because
radar is 5 Hz and windows are 2 s wide.

---

## 8. Alerts and the human in the loop

The on-board buzzer and LED were deliberately **not fitted**. Alerting is
host-side, which keeps the electronics simple and makes the alert path
testable without a person falling.

Three channels:

| Channel | Needs | Notes |
|---|---|---|
| Laptop chime | nothing | Generated 880 Hz two-partial tone, 0.7 s, played from memory via `winsound` on Windows |
| Windows toast | Windows 10/11 | PowerShell WinRT API, app ID `ShadowSense`, no install or admin |
| Telegram | bot token + numeric chat ID | Env vars only, never in source |

Rules:

- **Local chime first.** Remote channels run in a daemon thread with an 8 s
  timeout. A failed Telegram request cannot delay or stop the local alarm.
- **One alert per event.** Confirmation is latched; the chime and the remote
  notification each have their own “already sent” latch.
- **Simulation never pages anyone.** `dashboard/monitor.py` checks
  `snapshot["synthetic"]` and blocks toast/Telegram for simulated runs.
- **Test alerts are unmistakable.** They are headed
  `SHADOWSENSE TEST ALERT / No fall detected`, never the fall text.
- **Acknowledge** hides the red state without resetting the session; a new
  confirmed event alerts again.
- **Failure isolation.** Notification functions catch every exception and
  return `False`; the local chime never depends on them.

Credentials come only from:

```text
SHADOWSENSE_TELEGRAM_TOKEN
SHADOWSENSE_TELEGRAM_CHAT_ID
```

A phone number is not a chat ID, and a bot cannot start a conversation. The
person must message the bot first. `python -m software.notifications --discover`
lists the chats that have messaged it.

---

## 9. The two dashboards

### 9.1 `dashboard/app.py` — synthetic demonstration

- Generates artificial CSI-like windows with `software/synthetic_csi.py`.
- Trains a demo Random Forest on generated windows and reports a holdout score.
- Shows a CSI heatmap, classifier output, recent windows, model card and event
  history.
- Has a permanent “SIMULATION ONLY” banner.
- Never writes to `dataset/` and never sends remote alerts.
- Its holdout accuracy describes **only the generated patterns**, not a person.

This exists so the interface and decision logic can be demonstrated before
hardware arrives. It is not evidence.

### 9.2 `dashboard/monitor.py` — live engine view

- Runs the real `Engine`, fed by `Simulator` or `SerialSource`.
- Shows state, windows analysed, packets, confirmed/escalated counts, detector
  kind, activity, movement vs CSI probability, radar panel, subcarrier profile,
  decision log and source errors.
- Sidebar controls: input mode, ports, confirmation time, stillness threshold,
  audible alert, remote notifications, session label, CSV logging, reset.
- Refreshes every 0.5 s via a Streamlit fragment.
- A synthetic banner appears whenever the source is simulated.

This is the view used for real recordings.

---

## 10. Logging and dataset design

`software/logger.py` writes two CSVs per session, plus metadata.

### `windows.csv`

One row per analysis window:

`ts`, `wall_ts`, `iso_time`, `source`, `csi_prob`, `csi_fall`, `activity`,
`activity_conf`, then the 13 features.

### `events.csv`

One row per decision:

`ts`, `wall_ts`, `iso_time`, `source`, `state`, `reason`, `csi_prob`,
`csi_fall`, `radar_fall`, `radar_presence`, `radar_available`, `motion`,
`motion_rel`, `latency_s`.

### Session folders

If `SESSION_LABEL` is set (e.g. `P1-D1-R1` for participant-day-room), logs go
to:

```
dataset/sessions/P1-D1-R1/
├── windows.csv
├── events.csv
└── session.json
```

An empty label writes to `dataset/` and is for simulator runs only. The label
is sanitised so `..` cannot escape the sessions folder.

`session.json` records the source, window configuration, detector kind,
activity classifier, room ID, measured radar height, synthetic flag and
acceleration. This is PRD section 12 metadata: a CSV of numbers with no record
of the room or mount height cannot be reproduced later.

### The `source` column

Every row is marked `simulated` or `hardware`. This is the firewall between a
demo and a measurement:

- The trainer rejects simulated rows by default.
- The evaluator warns loudly if any input contains simulated rows.
- A simulated result must never enter a report.

### Wall-clock vs monotonic time

`ts` is session-relative monotonic time (good for windows and latency).
`wall_ts` is POSIX seconds and `iso_time` is local clock time. Labels are
typed in local clock time, so `evaluate.py` parses them as local, converts to
UTC, and matches against `wall_ts`. This avoids the classic bug where an IST
label is shifted by 5.5 hours and every fall is silently missed.

---

## 11. Evaluation methodology

`software/evaluate.py` scores decisions against a hand-written event sheet.

Label CSV:

```csv
session,start,end,activity,label
P1-D1-R1,2026-11-20 10:01:00,2026-11-20 10:02:00,empty,0
P1-D1-R1,2026-11-20 10:09:00,2026-11-20 10:09:05,controlled_fall,1
P1-D1-R1,2026-11-20 10:12:00,2026-11-20 10:12:05,bending,0
```

Metrics reported:

| Metric | Definition | Why it matters |
|---|---|---|
| Recall | detected falls ÷ scripted falls | Missed falls are the dangerous error |
| Precision | true confirmations ÷ all confirmations | Too many false confirmations and nobody trusts it |
| False alarms / hour | confirmations with no fall, per hour of normal activity | The number a caregiver feels |
| Escalations / hour | `uncertain` events per hour | The cost of cross-checking |
| Latency | fall start → confirmation | Seconds; median and range |
| Sensor failures | decisions with `radar_available=0` | Shows degraded operation |

**Accuracy is never reported.** Falls are rare, so a detector that always says
“normal” scores well and is useless.

Matching rules:

- A fall counts as detected only if a `confirmed` decision lands between its
  `start` and `end + tolerance` (default 10 s).
- A confirmation **before** a scripted fall is a false alarm, not a detection.
- One confirmation matches at most one fall, so a latched alert cannot be
  counted twice.
- Every confirmation that matches no fall is a false alarm, including during
  look-alikes (sitting down fast, bending, lying on the mat).

The three configurations to compare on the same labels:

- `csi_only`
- `radar_only`
- `hybrid`

The claim under test:

> Two dissimilar sensors, disagreeing, can escalate instead of confirming, and
> that reduces confirmed false alarms compared with either sensor alone.

If hybrid does not win, that is a finding, not a failure. A negative result
with clean numbers is a better project than a positive result nobody can
reproduce.

---

## 12. Training

`software/train.py` handles two tasks:

```powershell
# binary fall classifier
python -m software.train --csv dataset/labelled_windows.csv

# seven-class activity classifier
python -m software.train --task activity --csv dataset/labelled_windows.csv
```

Safeguards:

- **Session split.** Windows overlap, so a random row split leaks the same
  event into train and test. If a `session` column exists, the script uses
  `GroupShuffleSplit`. Without it, it refuses unless you pass
  `--allow-leaky-split`.
- **Simulated rows refused.** Rows with `source=simulated` are rejected unless
  `--allow-synthetic` is passed. A model fitted to the simulator’s own waveform
  proves nothing.
- **Unknown labels refused.** Activity labels must be one of the seven.
- **Small data warned.** Fewer than ~200 windows is a smoke test, not an
  evaluation.
- **Missing classes warned.** The model cannot predict classes it has never
  seen.

Model bundle:

```text
dataset/models/csi_fall.joblib      (fall task)
dataset/models/activity.joblib      (activity task)
dataset/models/*.metrics.json
```

The bundle stores the model, feature names, training source, row counts, split
type, classes and creation time.

---

## 13. Firmware and hardware

### 13.1 Sketches

| Sketch | Board | Role |
|---|---|---|
| `firmware/transmitter` | A | SoftAP + UDP flood at 100 Hz |
| `firmware/receiver` | B | CSI capture only |
| `firmware/receiver_merged` | B | CSI + radar on one USB cable (recommended) |
| `firmware/radar_bridge` | B or third board | Radar only |

All four **compile clean** with `arduino-cli 1.6.0`, ESP32 core 3.3.12, and
`DFRobot_HumanDetection` 1.0.0. None has been flashed.

Flash/RAM usage:

| Sketch | Flash | RAM |
|---|---|---|
| `transmitter` | 878,207 B (67%) | 47,028 B (14%) |
| `receiver` | 868,143 B (66%) | 45,340 B (13%) |
| `receiver_merged` | 879,335 B (67%) | 45,356 B (13%) |
| `radar_bridge` | 313,916 B (23%) | 22,824 B (6%) |

### 13.2 Bill of materials

| # | Item | Qty | Indicative price |
|---|---|---|---|
| 1 | DFRobot C1001 60 GHz mmWave (SEN0623) | 1 | ₹2,849 FabToLab / ₹3,779 element14 |
| 2 | ESP32-S3-DevKitC-1 N16R8, pre-soldered headers | 2 | ₹885 + 18% GST ≈ ₹1,044 each |
| 3 | USB-C **data** cables | 2 | ₹150–250 each |
| 4 | Female–female Dupont jumpers | 6–10 | ₹100 |
| 5 | 5 V power bank / charger (≥1 A) | 1 | owned or ~₹500 |
| 6 | LED + 330 Ω resistor (optional) | 1 | ₹10 |
| 7 | 100 µF capacitor (optional) | 1 | ₹10 |
| 8 | Radar ceiling mount, non-metal | 1 | ₹150–400 |
| 9 | Fall mat | 1 | ₹0–800 (safety) |

Expected total: **₹5,400–6,200**, inside the ₹7,000 cap.

**Do not substitute** an LD2410 / 24 GHz presence sensor. It detects presence
and micro-motion, not falls, and the radar half of the project silently
disappears. Do not add a camera, buzzer or relay.

### 13.3 Build order

1. Solder the 6-pin header to the radar if loose.
2. Solder headers to the ESP32 boards if needed.
3. Wire 5V, GND, TX→GPIO4, RX→GPIO5. **TX and RX cross.**
4. Fit the optional LED.
5. Photograph the wiring.
6. Check with a multimeter: 5 V to GND is not a short; no 5 V to 3V3 bridge.
7. Power board A first, then board B.

Board settings: `ESP32S3 Dev Module`, **USB CDC On Boot: Enabled** (otherwise
the USB port stays silent), Flash 16 MB, PSRAM OPI, upload 921600.

The verified `arduino-cli` FQBN:

```text
esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M
```

### 13.4 Bring-up ladder

Run these in order; each isolates one layer.

| # | Step | Pass looks like |
|---|---|---|
| 0 | Toolchain | `python tools/verify.py --firmware` → software PASS, firmware PASS |
| 1 | Radar alone, DFRobot example | presence changes when you walk in |
| 2 | Radar frames in `monitor.py` | Presence, Fall state, motion; no source errors |
| 3 | CSI link | `csi ready channel=6`, rate near 100/s, `radar=1` |
| 4 | Hand wave between boards | movement chart and subcarrier profile move |
| 5 | Stand still 30 s | movement settles, no alerts, state Normal |
| 6 | Sit, bend, lie on mat | at most “Check on this”, never “Fall confirmed” |
| 7 | Controlled fall on mat, two people | exactly one confirmation, chime + toast + Telegram |
| 8 | Stand up and walk | alert clears; no repeat for the same event |

A radar that answers but always returns zeros looks exactly like an empty room.
If presence never changes in step 1, fix the radar before touching CSI.

### 13.5 Placement

**CSI:** boards 2–3 m apart, 1.2–1.5 m height, clear line of sight, person
crosses the line, non-metal mounting, channel 6, boards still during a session.

**Radar:** overhead, facing straight down, 2.7 m in the reference test, ~4 m
detection diameter, cone clear of fans/curtains/cables, measured height written
into `INSTALL_HEIGHT_CM`, floor zone marked so participants lie in the same
place.

---

## 14. What has actually been verified

Date: 2026-11-24 · Windows · Python 3.13 · Streamlit 1.67.

| Check | Result |
|---|---|
| Test suite | **122 passed** |
| Simulated scenario at 4×–40× | **PASS**: one fall confirmed, zero during bending |
| Chime | **ok** |
| Windows toast | **observed working** |
| Telegram test message | **delivered to a real chat** |
| `tools/verify.py --firmware` | **software PASS, firmware PASS** |
| All four sketches compile | **yes** |
| Hardware flashed | **no** |
| Real CSI captured | **no** |
| Real radar reading | **no** |
| Real fall measured | **no** |

The 122 tests cover framing and CRC (including split reads and garbage
resync), window grid and burst recovery, feature extraction, the full 2×2
fusion table, seven-class activity labelling (including that a still room
reports `unknown`), fall and activity training paths (unknown labels and
simulated rows refused), the synthetic generator and demo classifier, the
simulation dashboard (`AppTest`), the live monitor, notification discovery and
test messages, the one-notification-per-event latch, notification failure
isolation, per-session logging and path safety, session metadata, scoring rules
and time-zone handling, the chime (including that a second fall is not silent
and one fall cannot chime twice), missed-event and stale-radar counts.

Six real defects were found and fixed before any hardware existed:

1. The frame decoder sliced the payload at the wrong offset, so **every
   hardware frame** would have failed to decode.
2. Local-time labels were parsed as UTC, shifting every fall by 5.5 h in IST.
3. At high throughput, `poll()` could evict samples before windows were built,
   and every window in a batch was matched to one radar frame.
4. `CsvLogger` wrote `dataset/windows.csv` even for a per-session recording,
   mixing simulation rows into the dataset root.
5. The live monitor called `render()` with three arguments while it accepted
   two, so the page would have raised `TypeError` on first load.
6. Acknowledging a simulated alert cleared state but left the red box visible
   until another interaction.

---

## 15. What is not proven

Be explicit about this in any report or conversation:

- No accuracy, recall, precision, false-alarm or latency number exists for a
  real person.
- No ESP32 or C1001 has been purchased, flashed or measured.
- Every threshold in `config.py` marked `PLACEHOLDER` is still a guess.
- The radar’s fall output has not been compared with its documentation on real
  hardware.
- It is unknown whether CSI can hold ~100 Hz while streaming over USB.
- It is unknown whether the model transfers to a new day or a new room.
- No hardware-confirmed fall has reached Telegram. The same code path was used
  for the test message, but no fall has occurred.
- The seven-class activity model has never been trained on real data. The
  running system reports three activities plus `unknown`.
- Acknowledgement exists in the dashboards, but the live fusion state machine
  still uses `uncertain` for degraded operation rather than a distinct
  `SENSOR_FAULT` state.

---

## 16. Design principles (the project’s “honesty rules”)

These are enforced in code, not just stated in prose.

1. **Simulated rows are labelled `source=simulated` and rejected by the
   trainer unless forced.** Synthetic results never enter a report.
2. **Evaluation splits by session, not by row.** Overlapping windows would
   otherwise leak and inflate every metric.
3. **Report precision, recall, false alarms per hour and latency — never
   accuracy alone.** `evaluate.py` prints those and refuses accuracy.
4. **A confirmation before a scripted fall is a false alarm.** A latched alert
   cannot be counted twice.
5. **The heuristic detector is a placeholder, not a result.**
6. **Each session writes to its own folder**, so two sessions cannot merge into
   one `events.csv`.
7. **`tools/verify.py` is the definition of “it works.”** A skip is reported as
   skipped; a fake pass is not.
8. **A failed remote notification cannot stop the local alarm.**
9. **A simulation never pages anyone.**
10. **A test alert never claims a person has fallen.**

---

## 17. Risks and limitations

| Risk | Impact | Mitigation |
|---|---|---|
| C1001 out of stock in India | Project blocked | Check stock before promising a date; do not substitute a 24 GHz sensor |
| Hardware arrives late | Compressed schedule | Plan B: radar-only, 14 days |
| CSI firmware does not work in 4 days | Hybrid claim lost | D12 hard cutoff; ship radar-only and say so |
| Radar library release differs | Wrong API calls | Compare with the installed example; API table in `wiring.md` |
| No fall participant | Fatal to data collection | Book two people early; use a mat |
| Moving cloth / fan in radar cone | False triggers | Keep cone clear; mount carefully |
| CSI channel changes mid-session | Invalid dataset | Stay on channel 6; do not move boards |
| Small dataset | Model overfits | Report the heuristic separately; do not ship a model trained on 300 windows |
| Single room / single participant | No generalisation claim | State it as a limitation |

Deliberate scope decisions:

- **No on-board buzzer/LED.** Host-side alerts only. GPIO 6/8 remain reserved.
- **Simulation is separate from hardware.** `app.py` never writes to
  `dataset/`.
- **One room, one participant.** No multi-room or multi-person claim.
- **Radar first.** It is the only sensor with a direct fall output.

---

## 18. Roadmap

`D0` = the day the order is placed.

| Phase | Days | Work | Gate |
|---|---|---|---|
| Order | D0–D2 | Order C1001 + both ESP32-S3 boards in one order; compile all sketches | G0: tracking number + firmware compiles |
| Dead time | D3–D5 | Type label sheet, build mount, book mat + second person, rehearse demo | G1 (D5): hardware in hand, else Plan B |
| Radar | D6–D8 | DFRobot example first, then `radar_bridge`; dashboard hardware mode | G2 (D8): 10 min of radar frames, no CRC errors |
| CSI | D9–D12 | Flash transmitter then receiver; hand-wave test | G3 (D12): 10 min of stable CSI; **hard cutoff** |
| Data | D13–D16 | Two sessions, two days apart, one participant, one room, mat, two people; 10 falls + 10 look-alikes per session | G4 (D16): sheet typed, `evaluate.py` produces the table |
| Numbers | D17–D19 | Run radar-only, CSI-only, hybrid; write limitations while numbers are visible | Do not retune after seeing test results |
| Buffer | D20–D21 | Demo rehearsal, wiring photos, re-record if noisy | — |

**Plan B (14 days):** drop CSI on D0, build radar-only. The report becomes “a
working radar fall detector with a documented fusion architecture and a
simulated-data demonstration of that architecture.” That is legitimate, but the
abstract must say so in the first paragraph.

The one sentence to keep:

> **Radar first, always.** The radar is a finished sensor with a fall output.
> The CSI is a research problem. Build the thing that works, then spend the
> remaining days on the thing that might.

---

## 19. Repository map

```
ShadowSense/
├── config.py                  every tunable number, with units
├── run_sim.py                 headless runner + pass/fail check
├── tools/verify.py            tests + simulation + optional firmware compile
├── tests/                     122 checks
├── software/
│   ├── protocol.py            binary framing shared with firmware
│   ├── sources.py             serial reader + scripted simulator
│   ├── signal_processing.py   Hampel, band-pass, spectral features
│   ├── features.py            window → 13-feature vector
│   ├── detector.py            CSI fall probability (heuristic or model)
│   ├── activity.py            seven-class activity (heuristic or model)
│   ├── fusion.py              cross-sensor decision state machine
│   ├── pipeline.py            windowizer + engine
│   ├── logger.py              CSV + session.json
│   ├── alerts.py              generated chime
│   ├── notifications.py       Windows toast + Telegram
│   ├── synthetic_csi.py       demo generator + demo classifier
│   ├── train.py               trains fall or activity model
│   └── evaluate.py            scores decisions against a label sheet
├── dashboard/
│   ├── app.py                 synthetic demonstration interface
│   └── monitor.py             live engine view (sim or hardware)
├── firmware/
│   ├── transmitter/           board A: SoftAP + UDP flood
│   ├── receiver/              board B: CSI only
│   ├── receiver_merged/       board B: CSI + radar, one USB cable
│   └── radar_bridge/          radar on its own board
├── docs/                      BOM, wiring, roadmap, test protocol,
│                              alerts setup, verification, PRD compliance
├── simulation/wokwi/          circuit bench: diagram, sim firmware, replay
└── dataset/                   CSV output (git-ignored content)
```

`simulation/wokwi/` is a circuit-level bench: it runs board B’s real pin map,
UART settings and `AA 55` framing in Wokwi, with synthetic CSI and scripted
radar standing in for the two things Wokwi cannot simulate. Its output is a
bench signal, never a measurement.

There are two copies on disk:

- **`ShadowSense/`** — the live working copy.
- **`ShadowSense-Portable/`** — a transfer copy with `Setup.cmd`,
  `Start-Menu.cmd` and a one-command install for another Windows laptop.

---

## 20. Quick start

```powershell
# one command: tests + simulation
.\.venv\Scripts\python.exe tools\verify.py

# headless simulated scenario
.\.venv\Scripts\python.exe run_sim.py
.\.venv\Scripts\python.exe run_sim.py --accel 8

# dashboards
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py
.\.venv\Scripts\python.exe -m streamlit run dashboard/monitor.py

# alert channels
.\.venv\Scripts\python.exe -m software.notifications --status
.\.venv\Scripts\python.exe -m software.notifications --discover
.\.venv\Scripts\python.exe -m software.notifications --test

# train
.\.venv\Scripts\python.exe -m software.train --task activity `
    --csv dataset/labelled_windows.csv

# score
.\.venv\Scripts\python.exe -m software.evaluate `
    --labels dataset/labels.csv `
    --events hybrid=dataset/events.csv
```

---

## 21. How to explain it at three lengths

### 30 seconds

> ShadowSense is a camera-free fall detector. It combines a 60 GHz radar, which
> reports fall state directly, with Wi-Fi CSI from two ESP32 boards, which
> senses body motion through radio reflections. A Python fusion layer confirms
> a fall only when both agree and the person stops moving; when they disagree,
> it asks a human to check. The software and all four firmware sketches are
> done and tested; the hardware is the next step.

### 2 minutes

> Falls are a serious problem in elder care, and the usual solutions are
> wearables people forget or cameras people reject. ShadowSense uses two
> privacy-preserving sensors instead. The radar is a finished 60 GHz module
> that reports presence and a fall bit. The CSI link measures how Wi-Fi
> multipath changes when a body moves. Each sensor has different failure modes:
> radar is fooled by moving cloth, CSI is fooled by sit-downs and bending.
>
> The pipeline decodes a CRC-checked binary protocol, groups CSI into 2-second
> windows, extracts 13 motion and spectral features, and computes a fall
> probability. A fusion state machine then applies a four-way table: both say
> fall → wait 2 seconds and confirm if the person is still; one says fall →
> “check on this”; neither → normal. A confirmed event triggers a laptop chime,
> a Windows toast and optionally Telegram. Everything is logged per session and
> scored with recall, precision, false alarms per hour and latency — never
> accuracy alone, because falls are rare.
>
> The honest status: 122 tests pass, the simulator confirms the scripted fall
> once and never during the bending look-alike, and all four sketches compile.
> No board has been flashed, so there is no accuracy number yet. The next step
> is the radar bring-up, then CSI, then two labelled sessions.

### 10 minutes

Use sections 2–11 above as the script: problem → two sensors → protocol →
pipeline → fusion → alerts → logging/evaluation → status. The key rhetorical
move is to keep repeating the distinction between **what the software proves**
and **what the hardware has not yet measured**.

---

## 22. Glossary

| Term | Meaning |
|---|---|
| **CSI** | Channel State Information — per-subcarrier amplitude/phase of a Wi-Fi channel |
| **Subcarrier** | One narrow frequency bin within a Wi-Fi channel; ESP32 HT20 gives 64 |
| **Fresnel zone** | The ellipsoid around the line between transmitter and receiver where motion perturbs the link most |
| **mmWave** | Millimetre-wave radar, here 60 GHz |
| **C1001** | DFRobot’s 60 GHz human detection radar module (SEN0623) |
| **Window** | A 2 s block of CSI samples, emitted every 0.5 s |
| **Baseline** | Slow median of motion, used to judge whether current motion is unusual |
| **Candidate** | Both sensors see a fall; waiting for stillness and confirmation time |
| **Confirmed** | Criteria met; displayed as “Possible fall”, not a diagnosis |
| **Uncertain** | Sensors disagree or a candidate timed out; displayed as “Check on this” |
| **Escalation** | An `uncertain` decision; the cost of cross-checking |
| **False alarm / hour** | Confirmed events with no fall, per hour of normal activity |
| **PRD** | Product Requirements Document; the 2.0 spec audited in `docs/prd-compliance.md` |
| **Wokwi** | A browser-based electronics simulator used for the circuit bench |
| **FQBN** | Fully Qualified Board Name, the `arduino-cli` board identifier |

---

## 23. Bottom line

ShadowSense is a well-scoped, honestly documented hybrid sensing project. Its
real contribution is not a new algorithm; it is the **architecture of
disagreement**: two cheap, privacy-preserving sensors, a small state machine
that escalates instead of guessing, and a measurement plan that refuses to
confuse a simulator with a person.

The software is ready. The hardware is specified. The next meaningful sentence
about this project can only be written after a board is flashed.
