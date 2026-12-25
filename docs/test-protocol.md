# Test protocol

The evaluation decides whether this project has a result or only a demo. Write
it down before collecting data, not after.

## Safety first

* Fall-like motions happen **on a mat**, with **two people present**: one
  performs, one watches. Never alone, never on a hard floor.
* Participant performs a controlled descent — kneel, then lie — not a real fall.
* Stop immediately on any pain or dizziness. Ten events per session is plenty.
* Record only what you need. Sessions are labelled by code (`S1-D2-R1`), not by
  name, and no video is captured: the whole point is that this system does not
  need a camera.

## Sessions

| Field | Meaning | Example |
|---|---|---|
| `session` | participant + day + room | `P1-D1-R1` |
| `source` | `hardware` or `simulated` | `hardware` |
| `label` | 1 = fall-like event, 0 = not | `0` |

Minimum for a claim: **2 sessions on 2 different days, 1 participant, 1 room.**
A third session is better if the calendar allows it. Two sessions on separate
days supports "works in this room, not just on this afternoon" — nothing more.
Say so in the report.

The second day is the one that matters: the referenced GitHub projects found
their models did not transfer to a new day. If yours does not either, that is a
finding, not a failure. Do not spend the second day on more of the same.

## Session labels are enforced by the software

Type the session label into the dashboard **before** recording. Logging then
goes to `dataset/sessions/<label>/windows.csv` and `events.csv`, so two
sessions cannot merge into one file. An empty label writes to `dataset/` and is
for simulator runs only.

## Script per session (~12 minutes)

| # | Activity | Duration | Expected |
|---|---|---|---|
| 1 | Empty room | 60 s | normal, no alerts |
| 2 | Sitting still | 120 s | normal |
| 3 | Walking around the room | 180 s | normal |
| 4 | Sit down fast (look-alike) | 5 × 5 s | check-on-this at most, never confirmed |
| 5 | Bend to pick something up (look-alike) | 5 × 5 s | check-on-this at most |
| 6 | Lie down on the mat (look-alike) | 5 × 5 s | check-on-this at most |
| 7 | Controlled fall-like descent | 5 × 5 s | confirmed, latency recorded |
| 8 | Stand up and walk away | 30 s | alert clears |

Mark the start and end time of every event to the second in a sheet. Labels
come from that sheet, never from the system's own output.

The sheet becomes a CSV with these exact columns:

```csv
session,start,end,activity,label
P1-D1-R1,2026-11-20 10:01:00,2026-11-20 10:02:00,empty,0
P1-D1-R1,2026-11-20 10:09:00,2026-11-20 10:09:05,controlled_fall,1
P1-D1-R1,2026-11-20 10:12:00,2026-11-20 10:12:05,bending,0
```

Timestamps may be ISO strings or epoch seconds. One row per activity, and the
rows for a session must cover the whole time the system was recording —
false-alarm rate is divided by the annotated hours, so unannotated quiet time
would silently change the denominator.

## What to record

`dataset/sessions/<label>/events.csv` and `windows.csv` are written
automatically. For each event also note, by hand:

* intended activity,
* start and end timestamp,
* whether the system confirmed, escalated or stayed normal,
* anything that disturbed the room (fan on, door open, someone walked past),
* the radar mount height in centimetres — it must match `INSTALL_HEIGHT_CM`
  on the Option H ceiling board (`radar_bridge_bt.ino`),
* the hardware layout in use: **Option H** (classic ESP32 ceiling node →
  Bluetooth dongle COM port + board B USB CSI port) is the default; note any
  session run on the Option B bench fallback or Option C Wi-Fi alternative so
  results are never pooled across layouts,
* whether board B's optional GPIO 6 red LED / active buzzer was fitted and
  working (it is an output only — it does not change the data, but note it if
  you use it as a local alert check).

## Metrics

`software/evaluate.py` computes all of these from the event log and your label
sheet. For each configuration — CSI only, radar only, hybrid — on held-out
sessions:

| Metric | Definition | Why |
|---|---|---|
| Recall | confirmed falls ÷ scripted falls | missed falls are the dangerous error |
| Precision | true confirmed ÷ all confirmed | too many false confirmations and nobody trusts it |
| False alarms / hour | confirmed events with no fall, per hour of normal activity | the number a caregiver actually feels |
| Escalations / hour | `uncertain` events per hour | the cost of cross-checking |
| Latency | scripted fall start → confirmation | seconds; report median and range |

Accuracy is **not** reported on its own: falls are rare, so a detector that
always says "normal" scores well and is useless. The script refuses to print it.

Matching rules, so the numbers mean what they say:

* A fall counts as detected only if a `confirmed` decision lands between its
  `start` and `end + tolerance` (default 10 s). A confirmation that happens
  *before* a scripted fall is a false alarm, not a detection.
* Every confirmation that matches no fall is a false alarm, including those
  during look-alikes (sitting down fast, bending, lying on the mat).
* One confirmation matches at most one fall, so a system that confirms once and
  stays latched does not get credit twice.


## Analysis rules

1. Split by `session`. Overlapping windows from the same session must never
   appear in both training and test.
2. Report the heuristic and the learned model separately.
3. Report the room, the mount height, and the participant count with every
   table.
4. Never merge simulated rows into a hardware table. The trainer rejects them
   for this reason; do not work around it for a report.

## The claim to test

> Two dissimilar sensors, disagreeing, can escalate instead of confirming, and
> that reduces confirmed false alarms compared with either sensor alone.

Test it by counting confirmed false alarms per hour for CSI-only, radar-only
and hybrid on the same sessions. If hybrid does not win, write that down. A
negative result with clean numbers is a better project than a positive result
nobody can reproduce.

## Reproducing a run

```powershell
# 0. prove the software still works before you trust a session
.\.venv\Scripts\python.exe tools\verify.py

# 1. record
#    dashboard -> Hardware mode -> set the session label -> start
#    Logging writes dataset/sessions/<label>/{windows,events}.csv

# 2. type the sheet into a CSV (session,start,end,activity,label)

# 3. train on the other sessions
.\.venv\Scripts\python.exe -m software.train --csv dataset/labelled_windows.csv

# 4. score each configuration on the same labels
.\.venv\Scripts\python.exe -m software.evaluate `
    --labels dataset/labels.csv `
    --events csi_only=dataset/sessions/P1-D1-R1/csi.csv `
    --events radar_only=dataset/sessions/P1-D1-R1/radar.csv `
    --events hybrid=dataset/sessions/P1-D1-R1/events.csv `
    --json dataset/metrics.json
```

Step 4 prints the table above directly. Use `--json` so the numbers in the
report can be traced back to a file instead of retyped by hand. If any input
carries `source=simulated` the script prints a warning — that is the
simulator being described, not a person, and it must not reach a results
section.

Keeping the three configurations apart takes one extra step per run: the
logger appends, so rename the session folder's `events.csv` after each
configuration before starting the next one.

```powershell
Rename-Item dataset\sessions\P1-D1-R1\events.csv hybrid.csv
```
