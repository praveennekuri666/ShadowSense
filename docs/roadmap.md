# Roadmap

## The calendar changed, so the plan changes

The build is 2–3 weeks, not 8. That is not a matter of working faster — it is a
matter of what the hardware can physically do in the time available. Here is the
arithmetic, because it drives every decision below.

| Constraint | Days |
|---|---|
| Total runway | 14–21 |
| Order → hardware in hand (Indian distributor) | 4–8 |
| Radar working (unknown library, untested module) | 2–3 |
| CSI working (first time this firmware runs at all) | 2–4 |
| Data collection (2 sessions, different days) | 4 |
| Numbers + report + demo | 3 |
| **Needed, optimistic** | **15** |
| **Needed, realistic** | **19** |

So: **21 days is tight but feasible. 14 days is feasible only in reduced scope.** 
The plan below commits to 21 and defines exactly where to cut if the deadline
is really 14.

`D0` = the day you place the order. Every other day is counted from it, because
that is the only fixed point — everything else depends on when hardware lands.

## The three dates that decide the project

| Date | Decision | If it fails |
|---|---|---|
| **Order placed (D0)** | In-stock C1001 from an Indian seller, expedited. | Project is not happening. Nothing else compensates. |
| **D5** | Hardware physically in hand. | Switch to Plan B today, do not wait another day hoping. |
| **D12** | CSI frames arriving at a stable rate. | Ship radar-only. CSI becomes "future work" in the report. |

D5 and D12 are hard. The failure mode that kills 2-week projects is waiting:
"it should arrive tomorrow" for four days straight.

---

## Plan A — 21 days

### D0–D2 · Order, and de-risk the firmware without hardware

* Order **C1001 (SEN0623) and both ESP32-S3 boards in one order**. Splitting the
  order duplicates shipping and eats a week. Total ₹5,333 of the BOM.
* Buy from whoever has stock *today* on Amazon.in / Robu / ThinkRobotics /
  Element14. A ₹200 markup is worth four days.
* Install Arduino IDE 2.x + ESP32 core 3.x, or `arduino-cli`.
* **Compile all four sketches now** with `tools\verify.py --firmware`. Compiling
  needs no board. This is free time you will otherwise spend on D9 discovering
  that a library call does not exist.

**Gate G0:** tracking number in hand. `tools\verify.py --firmware` compiles all
four sketches with zero errors.

### D3–D5 · Dead time, spent on things that are not hardware

* Type the label sheet template from `test-protocol.md` into a CSV, print it.
* Cut a mount: the radar wants overhead, facing down. A cardboard bracket taped
  to a shelf is fine for a prototype. Measure the height and write it down.
* Find the mat and the second person. Both are mandatory and both are
  scheduling problems, not technical ones — solve them now, not on D13.
* Rehearse the demo on the simulator so you know what "correct" looks like.

**Gate G1 (D5):** hardware in hand. Otherwise → Plan B.

### D6–D8 · Radar alive

* First, DFRobot's own example **unmodified**. Presence must flip when you walk
  in front of it. If their example does not work, no amount of your code will.
* Then `firmware/radar_bridge/radar_bridge.ino`. It is written against
  `DFRobot_HumanDetection` V1.0, whose calls were read from the real header:
  `begin()`, `configWorkMode(eFallingMode)`, `dmHumanData(eExistence)`,
  `dmHumanData(eMotion)`, `getFallData(eFallState)`, `dmInstallHeight(cm)`.
  If your installed release differs, copy the calls from its example sketch.
* Dashboard → Hardware mode → radar port only.

**Gate G2 (D8):** 10 minutes of radar frames, no CRC errors, no resets.

**This is the floor of the project.** From D8 onward you have a working,
demonstrable fall detector. Everything after this is upside. Treat it that way:
protective, not expansive.

### D9–D12 · CSI

* Flash transmitter, then receiver. This is the first time that firmware runs.
* Expect ~100 frames/s. If it is far lower, cut the payload before debugging
  anything else.
* Wave a hand between the boards: the subcarrier plot must move.

**Recommended shortcut:** put the radar on the receiver's UART1 and merge both
into one sketch. One board, one USB cable, one port. The host already handles
mixed frame types on a single stream (`SerialSource` routes by frame type, so
pass `radar_port=None`), so this needs no Python change — only the sketch. Fewer
devices, fewer power problems, one less thing to fail during a demo. The
USB-TTL adapter is then not needed.

**Gate G3 (D12):** 10 minutes of continuous CSI at a stable rate. **Hard
cutoff.** If missed: radar-only, and say so plainly.

### D13–D16 · Data

Two sessions, two days apart, one participant, one room, on a mat, two people
present. Ten fall-like descents and ten look-alikes per session.

**Gate G4 (D16):** sheet typed, `software/evaluate.py` produces the table.

### D17–D19 · Numbers and report

* Run `evaluate.py` for radar-only, CSI-only, hybrid.
* Write the limitations section *while* the numbers are in front of you.
* Do not retune thresholds after seeing test results. Note it and move on.

### D20–D21 · Buffer

Demo rehearsal, wiring photos, and whatever slipped. If nothing slipped, this is
the day you re-record a session because the first one was noisy.

---

## Plan B — 14 days (if the deadline is hard)

Same gates, compressed, with one structural change: **drop the CSI half on D0**
rather than on D12. A half-built second sensor is worth less than a finished
first one.

| Days | Work |
|---|---|
| D0–D2 | Order radar + **one** board (₹4,600). Compile-check what exists. |
| D3–D5 | Dead time as above. Gate: hardware in hand. |
| D6–D8 | Radar bring-up. Gate: working detector. |
| D9–D11 | Bridge → dashboard → alert output (chime, Windows toast, Telegram on `confirmed`). |
| D12–D13 | **One** session of data. |
| D14 | Numbers + report skeleton. |

What the report becomes: *a working radar fall detector with a documented
fusion architecture and a simulated-data demonstration of that architecture.*
That is a legitimate project. It is not the hybrid study, and the abstract must
say so in the first paragraph.

---

## What is cut, and what it costs

| Cut | Cost to the project |
|---|---|
| Third session / second day beyond two | Cannot claim day-transfer robustness, which is the most interesting finding in the literature you cited. Keep the 2-day gap; it is cheap. |
| Learned model (`train.py`) | Two sessions will not produce enough clean windows to beat a tuned rule. Ship the heuristic and report it as rule-based. **Do not** ship a model trained on 300 windows. |
| Mount height sweep | Fix one height, state it, note it as a limitation. |
| Multi-room | Gone. One room. |
| CSI-only and radar-only baselines | Needed for the headline fusion claim. If time is short, report radar-only vs hybrid only and say the CSI-only baseline was not measured. |

## Risks, ranked by what actually kills the project

| Risk | Likelihood | Mitigation |
|---|---|---|
| C1001 out of stock in India | Medium | Check stock *before* promising a date. Do not substitute a 24 GHz presence sensor — it cannot report falls. |
| Hardware arrives D8, not D5 | Medium | Plan B immediately, no waiting. |
| CSI firmware does not work in 4 days | Medium-high | D12 cutoff. This is why the radar comes first. |
| Radar library release differs from the verified header | Low | `arduino-cli lib list` prints the version; compare it with the API table in `docs/wiring.md`. |
| Nobody available to be the fall participant | Low but fatal | Book the two people on D3. |
| Deadline moves earlier than stated | Unknown | D8 gate means you always have something to show. |

## The one sentence to keep

**Radar first, always.** The radar is a finished sensor with a fall output. The
CSI is a research problem. In a 3-week window, build the thing that works, then
spend the remaining days on the thing that might.

## Already done

| Item | Where |
|---|---|
| Binary protocol (host + firmware) | `software/protocol.py`, `firmware/*` |
| Windowizer, features, detector, fusion, logging | `software/` |
| Simulated end-to-end run with pass/fail | `run_sim.py` |
| Dashboard with audible confirmation | `dashboard/app.py`, `software/alerts.py` |
| Seven-class activity path incl empty room (heuristic + trained model) | `software/activity.py`, `software/train.py --task activity` |
| Simulation screen with synthetic-only banner | `dashboard/app.py`, `software/synthetic_csi.py` |
| Windows toast + Telegram notification channels | `software/notifications.py` |
| Alert acknowledgement and test alerts | `dashboard/app.py`, `dashboard/monitor.py`, `software/alerts.py` |
| Training script with leak-free split | `software/train.py` |
| Evaluation script (recall, precision, FA/h, latency) | `software/evaluate.py` |
| Test suite, 122 checks | `tests/` |
| One-command verification | `tools/verify.py` |
| Versions, commands and results | `docs/verification.md` |
| Four sketches, incl. merged CSI+radar board | `firmware/` |
| BOM, wiring, test protocol | `docs/` |

Everything that does not need a board is tested. All four sketches compile
against esp32 core 3.3.12 and `DFRobot_HumanDetection` 1.0.0, which retires the
API and syntax errors; only a flashed board can retire the rest.
