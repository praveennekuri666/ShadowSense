# PRD compliance

ShadowSense 2.0 PRD v1.0, checked against the repository on 2026-11-24,
updated 2026-12-24 for the Option H Bluetooth ceiling radar layout and the
receiver board B GPIO 6 red LED / buzzer alert output, and re-checked 2026-12-25
after all six firmware sketches compiled clean and the `radar_bridge_bt` setPin
compile error was fixed.
"Implemented" means the code exists and is covered by the test suite; it does
**not** mean it has been measured, because no board has been flashed.

## Functional requirements

| ID | Requirement | Status | Where |
|---|---|---|---|
| FR-01 | Capture real Wi-Fi CSI | Code complete, **blocked on hardware** | `firmware/transmitter`, `firmware/receiver`, `software/sources.py` |
| FR-02 | Receive C1001 radar data | Code complete, **blocked on hardware** | `firmware/radar_bridge_bt` (Option H: classic ESP32 → Bluetooth SPP → COM port), `firmware/radar_bridge_wifi` (Option C), `firmware/receiver_merged` (Option B), `firmware/radar_bridge`, `software/sources.py` |
| FR-03 | Timestamps for both sensors | Implemented | `software/protocol.py`, `software/logger.py` (`wall_ts`, `iso_time`) |
| FR-04 | Detect human movement | Implemented | `software/features.py` (`motion`), `software/activity.py` |
| FR-05 | Classify the PRD activities | Implemented; heuristic covers 3 of 7, trained model covers all 7 | `software/activity.py`, `software/train.py --task activity` |
| FR-06 | Identify fall-like movement | Implemented | `software/detector.py` |
| FR-07 | Combine CSI and radar | Implemented | `software/fusion.py` |
| FR-08 | Temporal fall confirmation | Implemented | `software/fusion.py` (`confirm_sec`, stillness gate) |
| FR-09 | Audible fall alert | Implemented host-side: laptop chime, Windows toast (verified), Telegram (test delivered 2026-11-24), acknowledge and test alerts. Optional on-board alert on receiver board B: GPIO 6 drives a red LED or active buzzer while a confirmed alert is unacknowledged (host `ALERT` frame over USB, 1 s heartbeat, 3 s fail-safe timeout; software unit-tested, firmware **compiles clean 2026-12-25, not yet flashed or run on hardware**) | `software/alerts.py`, `software/notifications.py`, `software/protocol.py`, `software/sources.py`, `dashboard/app.py`, `dashboard/monitor.py`, `firmware/receiver`, `firmware/receiver_merged` |
| FR-10 | Live sensor display | Implemented | `dashboard/app.py` |
| FR-11 | Save events to CSV | Implemented | `software/logger.py`, per-session folders |
| FR-12 | Export experimental results | Implemented | `software/evaluate.py --json` |

## Activity classes (PRD section 11)

The labels are a single contract, `software.activity.ACTIVITIES`: walking,
sitting, standing, lying, bending, falling and empty room (`empty`).

| Source | Can label | Cannot label |
|---|---|---|
| `HeuristicActivity` (default, no data) | walking, bending, falling | sitting, standing, lying, empty — reports `unknown` |
| `ActivityModel` (trained) | all seven | nothing, but only as well as its training data |

The heuristic deliberately returns `unknown` for a still room. A rule cannot see
posture or an empty room through one CSI link, and the PRD forbids treating
lying as a fall. Activity is **reported, not used as a trigger**: it is computed
after the CSI decision and never creates a fall on its own.

Training:

```powershell
.\.venv\Scripts\python.exe -m software.train --task activity `
    --csv dataset/labelled_windows.csv
```

The script refuses unknown labels, refuses simulated rows by default, splits by
session, and warns when fewer than seven activities are present.

## Fusion (PRD section 8)

| PRD stage | Implementation |
|---|---|
| 1. Movement detection | `features.extract` → `motion`, compared with a slow room baseline |
| 2. Fall candidate | `HeuristicDetector` / `ModelDetector` → `csi_fall`; radar fall bit |
| 3. Temporal confirmation | `FusionEngine`: `CONFIRM_SEC` of agreement plus immobility |

Decision mapping:

| PRD name | Code value | Display |
|---|---|---|
| NORMAL | `normal` | Normal |
| UNCERTAIN | `uncertain` | Check on this |
| POSSIBLE FALL | `confirmed` | Possible fall |

`confirmed` in the CSV means "met the configured criteria", which is exactly the
PRD's POSSIBLE FALL. It is not a diagnosis, and the dashboard now says so.

Degraded operation: if no radar frame arrives within `RADAR_STALE_S`, every
decision records `radar_available=0` and the reason says "no radar", so a
CSI-only decision cannot be reported as hybrid.

## Alert channels (PRD section 15)

| Channel | Status |
|---|---|
| Laptop chime | Implemented and tested (`software/alerts.py`), including a CLI player |
| Windows toast | Implemented and **observed working** on the development machine (2026-11-23) |
| Telegram | Implemented; a marked test message was delivered to a real chat (2026-11-24). No hardware-triggered fall has been sent yet (`docs/telegram-setup.md`) |
| Buzzer + red LED | **Optional on receiver board B since 2026-12-24:** GPIO 6 goes HIGH for a red LED (330 Ω to GND) or active buzzer via NPN transistor while a confirmed alert is unacknowledged; LOW on acknowledge, alert clear, session close, or 3 s without host heartbeat. "Send test alert" pulses it ~2 s. Host framing/serial write are unit-tested; firmware **compiles clean 2026-12-25, not yet flashed or run on hardware**; GPIO 8 remains reserved for a future button (`docs/wiring.md`) |
| Acknowledge | Both dashboards acknowledge; the live view hides the red state without resetting the session, and a new event alerts again |
| Test alert | Both dashboards, plus `python -m software.notifications --test`; sends a message headed **TEST ALERT**, never the fall text |
| Failure isolation | Notification functions catch every exception; local chime never depends on them |

The notification unit is deliberately soft: a failed Telegram request or toast
returns `False`, is logged, and cannot stop the local alarm. Setup, chat-ID
discovery and troubleshooting are in `docs/telegram-setup.md`; credentials come
only from the two environment variables and are never written to the repository.

## Non-functional requirements

| Requirement | Status |
|---|---|
| Camera-free, no audio recording, local processing | Held; the only audio is a generated output tone |
| Detect disconnections | Radar staleness, port errors surfaced in the dashboard |
| Record invalid measurements | CRC and framing counters; `source` on every row |
| Timestamp consistency | `wall_ts` (POSIX) plus local ISO, same clock as labels |
| Avoid repeated alerts | Confirmation is latched; one local chime and at most one remote notification per event; tests cover both latches |
| No remote alert from a simulation | Enforced in `dashboard/monitor.py`: `snapshot["synthetic"]` blocks toast/Telegram; simulator falls stay local |
| Remote failure cannot delay the local alarm | Chime is raised first; toast/Telegram run in a daemon thread with an 8 s socket timeout |
| ~1 s dashboard update | Live pipeline refreshes at 0.5 s; the simulation screen exposes 200–3000 ms (default 1400 ms as in the reference layout) |
| Alert latency under 5 s | `CONFIRM_SEC` default 2 s; measured by `evaluate.py` |
| Continuous logging | Per-session folders, append-only CSVs |
| Normal activities not alarmed | Simulation: 0 confirmations during bending |

## Dataset metadata (PRD section 12)

Each labelled session writes `dataset/sessions/<label>/session.json` with the
source, window configuration, detector kind, room identifier and measured radar
height. The session label carries participant, day and room (`P1-D1-R1`).

PRD fields and their source:

| Field | Source |
|---|---|
| Participant, room, day | session label; room also in `session.json` |
| Sensor position | radar height in `session.json`; board placement in the test notes |
| Timestamp | `ts`, `wall_ts`, `iso_time` per row |
| CSI measurements | feature columns per window |
| Radar observations | radar columns per decision |
| Predicted activity | `activity`, `activity_conf` per window |
| Final decision | `events.csv` (`state`, `reason`) |

Synthetic runs are marked `source=simulated` and are rejected by the trainer
unless explicitly forced.

## Experiments A/B/C (PRD section 13)

`software/evaluate.py` scores any number of configurations against the same
label sheet, which is how A, B and C are compared:

```powershell
.\.venv\Scripts\python.exe -m software.evaluate `
    --labels dataset/labels.csv `
    --events csi_only=dataset/sessions/P1-D1-R1/csi_only.csv `
    --events radar_only=dataset/sessions/P1-D1-R1/radar_only.csv `
    --events hybrid=dataset/sessions/P1-D1-R1/hybrid.csv `
    --json dataset/metrics.json
```

The three recordings themselves require hardware. No experiment has been run,
and no metric in this repository comes from a person. The score table includes
missed events and the count of decisions made while the radar was stale
(`radar_available = 0`), as section 18 asks.

## Acceptance criteria (PRD section 14)

| # | Criterion | Status |
|---|---|---|
| 1 | Firmware captures real CSI | Blocked: no board |
| 2 | C1001 talks over UART | Blocked: no sensor |
| 3 | Both streams timestamped and recorded | Code ready; hardware blocked |
| 4 | Dashboard shows live sensors | Software verified in simulation |
| 5 | Pipeline processes real measurements | Pipeline ready; no real input yet |
| 6 | Fusion outputs normal/uncertain/possible fall | Implemented and tested |
| 7 | Buzzer responds to alerts | Met by the host alert stack (chime, toast, Telegram) plus optional on-board GPIO 6 red LED / active buzzer on receiver board B for confirmed unacknowledged alerts; host path tested, board firmware **compiles clean 2026-12-25 but not yet flashed or run on hardware** |
| 8 | CSI-only, radar-only, hybrid documented | Method ready; measurements blocked |
| 9 | Metrics from real held-out data | Blocked: no dataset |
| 10 | Reproducible install | Documented; verified on this machine |

## Code structure: PRD proposal vs repository

The PRD proposes filenames that predate the implementation. The mapping is:

| PRD file | Actual module |
|---|---|
| `software/csi_receiver.py`, `radar_receiver.py` | `software/sources.py` (one serial reader routes by frame type) |
| `software/signal_processing.py` | `software/signal_processing.py` |
| `software/feature_extraction.py` | `software/features.py` |
| `software/activity_classifier.py` | `software/activity.py` |
| `software/fall_detection.py` | `software/detector.py` |
| `software/sensor_fusion.py` | `software/fusion.py` |
| `software/data_logger.py` | `software/logger.py` |
| `software/notifications` (PRD section 15) | `software/notifications.py` |
| Simulation dashboard | `dashboard/app.py` |
| Live pipeline dashboard | `dashboard/monitor.py` |
| — | `software/synthetic_csi.py` (demo generator; never logged as hardware) |
| `firmware/esp32_transmitter` | `firmware/transmitter` |
| `firmware/esp32_csi_receiver` | `firmware/receiver`, `firmware/receiver_merged` |
| `firmware/c1001_radar` | `firmware/radar_bridge`, `firmware/radar_bridge_bt` (Option H selected), `firmware/radar_bridge_wifi` (Option C), `firmware/receiver_merged` (Option B) |
| `models/activity_model.pkl` | `dataset/models/activity.joblib` |

The PRD's `dataset/raw` and `dataset/processed` are replaced by
`dataset/sessions/<label>/`, which keeps a recording, its events and its
metadata together.

## Known gaps

1. **Hardware**: nothing flashed, no radar reading, no CSI capture (blocking 1, 2, 3, 5, 8, 9).
2. **Telegram from a real fall**: the test message was delivered to a real chat
   on 2026-11-24, but no hardware-confirmed fall has triggered the channel yet.
   Windows toasts are verified on the development machine.
3. **Seven-class activity**: supported by the training path, but until a real
   labelled dataset exists the running system reports three activities plus
   `unknown`.
4. **Acknowledgement and sensor-fault states**: acknowledgement exists in the
   simulation interface; the live fusion state machine still uses
   `uncertain` for degraded operation rather than a distinct `SENSOR_FAULT`
   state.
5. **Room/participant generalisation**: impossible to assess without the
   experiments in section 18.
6. **Board B GPIO 6 alert output**: the host-side `ALERT` frame, heartbeat, OFF
   on close/acknowledge and operator-only gating are unit-tested, and the
   `receiver` / `receiver_merged` firmware edits that parse the frame and drive
   GPIO 6 **compile clean** (2026-12-25), but they have not been flashed or run
   on a real board; no LED or buzzer has been measured. `radar_bridge_bt`
   also compiles clean (2026-12-25) but has not been flashed, and no Bluetooth
   radio was detected on this laptop (USB dongle required).

## Deliberate scope decisions

| Decision | Date | Detail |
|---|---|---|
| On-board buzzer/LED omitted | 2026-11-22 | FR-09 is met by the host alert stack (chime, Windows toast, Telegram). No GPIO driver or host→board alert command is built; GPIO 6 and 8 stay reserved in `docs/wiring.md` in case this changes. Acceptance criterion 7 is met through those host channels, and this audit says so rather than claiming a buzzer exists. *(Superseded for board B by the next row, 2026-12-24.)* |
| Board B GPIO 6 alert output added (supersedes the omission above for board B) | 2026-12-24 | Optional red LED (GPIO 6 → 330 Ω → GND) or active buzzer via NPN transistor driven by host `ALERT` frames (type `0x04`) on board B's USB CSI port while a confirmed alert is unacknowledged; heartbeat 1 s, board timeout 3 s; off on acknowledge/clear/close. Remote viewers never write to the port. Host path unit-tested; firmware compiles clean 2026-12-25, not yet flashed or run on hardware. GPIO 8 remains reserved. |
| Simulation is separate from hardware | 2026-11-22 | `dashboard/app.py` runs generated CSI only, labels every number synthetic and never writes to `dataset/`. Real recordings are shown by `dashboard/monitor.py`. |
