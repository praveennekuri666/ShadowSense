# What has actually been verified

No hardware has been purchased, so nothing here is a measurement. This page
records what was checked, with the versions used, so a claim in the report can
be traced to a command.

Date: 2026-11-24 · Machine: Windows, Python 3.13, Streamlit 1.67

## Software

| Check | Command | Result |
|---|---|---|
| Test suite | `python -m pytest tests -q` | **122 passed** (2026-11-24) |
| Simulated scenario, 20× | `python run_sim.py --accel 20 --no-log` | **PASS**: 1 fall confirmed, 0 during bending |
| Simulated scenario, 8× | `python run_sim.py --accel 8 --no-log` | **PASS** |
| Local chime, toast and test alert | `python -m software.notifications --test` | chime **ok**, Windows toast **observed**, Telegram **delivered to a real chat** (2026-11-24) |
| Everything at once | `python tools/verify.py --firmware` | **software PASS, firmware PASS** (2026-11-24; 122 checks) |

What the 122 checks cover: framing and CRC (including split reads and garbage
resync), window grid and burst recovery, feature extraction, the full 2×2
fusion decision table, seven-class activity labelling (including that a still
room reports `unknown` rather than guessing a posture or an empty room), the
fall and activity training paths (unknown labels and simulated rows refused),
the synthetic generator and demo classifier, the simulation interface
(`AppTest`, including Start/Stop/Reset, the simulation-only banner, the alert
box, acknowledgement and the test alert), the live monitor (rendering, both
alert toggles, and that its test button reaches the shared notification path),
notification discovery and the marked test message, the one-notification-per-
event latch, notification failure isolation, per-session logging and path
safety, session metadata, scoring rules and time-zone handling, the
confirmation chime (including that a second fall is not silent and one fall
cannot chime twice), missed-event and stale-radar counts, and a
simulation-interface smoke test.

Six real defects were found by these checks and fixed before any hardware
existed:

1. The frame decoder sliced the payload at the wrong offset, so **every
   hardware frame** would have failed to decode — the simulator never used
   that path.
2. Label timestamps written in local time were parsed as UTC, shifting every
   fall label by the UTC offset (5.5 h in IST).
3. At high throughput, `poll()` could push samples out of the 20 s buffer
   before windows were built from them, and every window in a batch was
   matched to one radar frame instead of the frame nearest in time.
4. `CsvLogger` created `dataset/windows.csv` even when only asked for a
   per-session recording, mixing unlabelled simulation rows into the dataset
   root; the logger now writes only inside the session folder it is given.
5. The live monitor called `render(engine, audio, notify)` while the function
   accepted only two arguments, so the page would have raised `TypeError` on
   first load. The test that now renders the monitor catches it.
6. Acknowledging a simulated alert cleared the state but left the red box on
   screen until another interaction; acknowledgement now reruns immediately.

## Firmware

Toolchain: `arduino-cli` 1.6.0, `esp32:esp32` core 3.3.12,
`DFRobot_HumanDetection` 1.0.0 (installed from the release zip — it is not in
the Arduino library index).

FQBN used:

```
esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M
```

| Sketch | Flash | RAM | Result |
|---|---|---|---|
| `transmitter` | 878,207 B (67%) | 47,028 B (14%) | compiles |
| `receiver` | 868,143 B (66%) | 45,340 B (13%) | compiles |
| `receiver_merged` | 879,335 B (67%) | 45,356 B (13%) | compiles |
| `radar_bridge` | 313,916 B (23%) | 22,824 B (6%) | compiles |

Compiling retired two errors that would otherwise have been discovered on
hardware day:

* `wifi_csi_info_t::rx_ctrl` is a struct in esp32 core 3.x, not a pointer.
* A build cache left half-written by an interrupted compile produced a link
  error that looks like a code bug; `tools/verify.py --clean` clears it.

**Not verified:** that the sketches run. Nothing has been flashed, the radar
has never answered, and no CSI has been captured. The first three items in
`docs/wiring.md` under "Sanity checks" are the first real test.

## Reliability runs

The simulation was run at 4×, 8×, 12×, 16×, 20×, 30× and 40× real time. The
fall was confirmed exactly once at every speed after the burst-handling fix.
Before it, 20× lost the fall entirely (0 confirmations, 96 windows instead of
120) — a speed-dependent failure that would have looked like a flaky demo.

## What this does not prove

* Any accuracy number. The simulator is scripted, not recorded.
* That a hardware-confirmed fall reaches Telegram. The same `send_possible_fall`
  path is used and the test message was delivered, but no fall has occurred yet.
* That the radar's fall output matches the library's documentation.
* That CSI can be captured at ~100 Hz while streaming over USB.
* That the model transfers to a new day or a new room.
