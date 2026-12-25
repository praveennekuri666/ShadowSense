# What has actually been verified

No hardware has been purchased, so nothing here is a measurement. This page
records what was checked, with the versions used, so a claim in the report can
be traced to a command.

Date: 2026-12-07 for the software results, re-checked 2026-12-22 after phone /
laptop access was added, 2026-12-23 after the ceiling UDP radar path was
added, 2026-12-24 after the Bluetooth ceiling radar sketch and diagrams were
added, and 2026-12-25 after the receiver board B GPIO 6 red LED / buzzer alert
output was added and all six sketches were compiled.
Machine: Windows, Python 3.13, Streamlit 1.67.

## Software

| Check | Command | Result |
|---|---|---|
| Test suite | `python -m pytest tests -q` | **149 passed** (2026-12-25) |
| Ceiling radar host path | `python -m pytest tests/test_radar_udp.py -q` (also in the suite) | **2 passed**: `udp:PORT` parsing, 16-byte `AA 55` radar frames received over UDP, corrupt datagram ignored (2026-12-23) |
| Board B alert host path | `python -m pytest tests/test_board_alert.py tests/test_alerts.py tests/test_protocol.py -q` (also in the suite) | **passed**: 10-byte host→board `ALERT` frame encode/decode, 1 s ON heartbeat, OFF on acknowledge/close, no-op without a CSI port, write-failure isolation, LED/buzzer on only for confirmed unacknowledged real hardware alerts (2026-12-24) |
| Simulated scenario, 20× | `python run_sim.py --accel 20 --no-log` | **PASS**: 1 fall confirmed, 0 during bending |
| Simulated scenario, 8× | `python run_sim.py --accel 8 --no-log` | **PASS** |
| Local chime, toast and test alert | `python -m software.notifications --test` | chime **ok**, Windows toast **observed**, Telegram **delivered to a real chat** (2026-11-24) |
| Live monitor on a laptop and a phone-sized viewport | headless Chrome 390×844 and 1440×900 → `http://localhost:8517` and `http://<lan-ip>:8517` | laptop URL keeps controls; LAN URL shows the **read-only** live view of the same engine; metrics advance every 0.5 s; no horizontal overflow (2026-12-22) |
| Share script | `python tools/share_monitor.py --port 8518 --no-browser` | banner printed, server healthy; LAN viewer waited for the host, then showed the live session; a busy port exits with a message (2026-12-22) |
| Public link, no account | `python tools/share_monitor.py --tunnel ssh` (serveo.net relay), opened in a real browser | link passed the health check, showed the Serveo warning once, then **Continue to Site** loaded the live monitor as a **read-only** view of the host's running engine; metrics advanced; no horizontal overflow (2026-12-22) |
| Everything at once | `python tools/verify.py --firmware` | **software PASS + firmware PASS** (2026-12-25; 149 checks + simulation + all six sketches compiled with arduino-cli 1.6.1, esp32 core 3.3.12) |

What the 149 checks cover: framing and CRC (including split reads and garbage
resync), the host→board B `ALERT` frame (10-byte layout, 1 s heartbeat, OFF on
close/acknowledge, no-op without a CSI port, write failure isolation, and that
the board output is gated off for simulation, muted or acknowledged alerts),
window grid and burst recovery, feature extraction, the full 2×2
fusion decision table, seven-class activity labelling (including that a still
room reports `unknown` rather than guessing a posture or an empty room), the
fall and activity training paths (unknown labels and simulated rows refused),
the synthetic generator and demo classifier, the simulation interface
(`AppTest`, including Start/Stop/Reset, the simulation-only banner, the alert
box, acknowledgement and the test alert), the live monitor (rendering, both
alert toggles, that its test button reaches the shared notification path, and
that a remote request gets the read-only view with no controls), the remote
access helpers (only a loopback Host header counts as the operator, forwarded
headers never do, LAN URL, tunnel commands and URL parsing, the built-in
OpenSSH relay fallback, and that a printed public URL only counts once its
health check answers), the Wi-Fi radar path on the host (the `udp:5556` radar
port, radar frames arriving as UDP datagrams, a corrupt datagram being ignored,
and Hardware mode offering "Wi-Fi radar (UDP 5556)"), notification
discovery and the marked test message, the one-notification-per-event latch,
notification failure isolation, per-session logging and path safety, session
metadata, scoring rules and time-zone handling, the confirmation chime
(including that a second fall is not silent and one fall cannot chime twice),
missed-event and stale-radar counts, and a simulation-interface smoke test.

Not verified for phone / laptop access: a physical phone (the phone-sized
checks used a browser viewport); end-to-end `cloudflared`, `ngrok` and
`tailscale` links (the `cloudflared` quick tunnel registered a connection but
its `trycloudflare.com` hostname returned NXDOMAIN from Cloudflare and Google
DNS on 2026-12-22, matching a Cloudflare Community outage report; `ngrok` and
`tailscale` need accounts and were not exercised beyond command/URL tests);
or Windows Firewall behaviour on a second device's first connection. The
`ssh` relay was tested end-to-end, but the free localhost.run tier answered its
health check while loading only a blank Streamlit shell in the browser, so
serveo.net is tried first and localhost.run remains only a fallback.

Not verified for the ceiling radar over Wi-Fi: `radar_bridge_wifi.ino`, the
UDP relay in `receiver_merged.ino` and the `udp:5556` monitor option **compile
clean** (2026-12-25) and the host UDP path is unit-tested, but nothing has been
flashed or exercised on real boards. In particular, UDP broadcast across board
A's SoftAP to board B, board B receiving UDP while in promiscuous CSI mode, and
the Windows Firewall rule for the direct-to-laptop path are all untested. The
monitor option only appears after restarting the monitor.

Not verified for the ceiling radar over Bluetooth (Option H):
`radar_bridge_bt.ino` **compiles clean** for `esp32:esp32:esp32` (2026-12-25)
and the host already accepts separate CSI and radar serial ports (covered by
the existing live-serial tests), but nothing has been paired or streamed over
Bluetooth. The laptop reported no Bluetooth radio (`bthserv` stopped, no
Bluetooth PnP device), so a USB dongle is required before pairing; Windows
COM-port assignment, SPP pairing with PIN `1234`, the classic-ESP32 Bluetooth
stack together with `DFRobot_HumanDetection`, and range through a ceiling/floor
are all untested. Diagram generation/rendering is checked; a Bluetooth device
is not.

Not verified for the board B alert output: `receiver.ino` and
`receiver_merged.ino` gained a host→board `ALERT` frame parser and GPIO 6
HIGH/LOW driver with a 3 s heartbeat timeout; both **compile clean**
(2026-12-25) but have **not been flashed or run on hardware**. No red LED or
buzzer has been wired, no GPIO 6 voltage measured, and the ~2 s **Send test
alert** pulse and confirmed-alert behaviour have not been observed on a board.
Only the host-side frame encoding, serial write with fake pyserial in the test
suite, heartbeat/OFF logic, gating and failure isolation are tested. The
monitor's optional `board_test_until` pulse is checked through the Streamlit
test harness on the simulated engine (which has no board output).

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
7. `radar_bridge_bt.ino` called `SerialBT.setPin(BT_PIN)` before `begin()` and
   with one argument; on esp32 core 3.3.12 the signature is
   `setPin(const char *pin, uint8_t pin_code_len)` and it must be called after
   `begin()`. Fixed to `SerialBT.setPin(BT_PIN, 4)` after `begin()`; the next
   compile succeeded (2026-12-25).

## Firmware

Toolchain (2026-12-25): `arduino-cli` 1.6.1, `esp32:esp32` core 3.3.12,
`DFRobot_HumanDetection` 1.0.0 (installed from the release zip — it is not in
the Arduino library index). All six sketches below were compiled clean with
`python tools/verify.py --firmware` on 2026-12-25.

FQBN used for boards A and B (ESP32-S3):

```
esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M
```

FQBN used for board C (classic ESP32):

```
esp32:esp32:esp32
```

| Sketch | Flash | RAM | Result (compiled 2026-12-25) |
|---|---|---|---|
| `transmitter` | 878,207 B (67%) | 47,028 B (14%) | compiles |
| `receiver` | 868,539 B (66%) | 45,364 B (13%) | compiles (includes GPIO 6 alert output) |
| `receiver_merged` | 891,435 B (68%) | 47,052 B (14%) | compiles (includes UDP relay + GPIO 6 alert output) |
| `radar_bridge` | 313,916 B (23%) | 22,824 B (6%) | compiles |
| `radar_bridge_wifi` (classic ESP32) | 892,172 B (68%) | 47,376 B (14%) | compiles |
| `radar_bridge_bt` (classic ESP32) | 1,061,320 B (80%) | 41,908 B (12%) | compiles (after fixing the `setPin` call) |

Compiling retired these errors that would otherwise have been discovered on
hardware day:

* `wifi_csi_info_t::rx_ctrl` is a struct in esp32 core 3.x, not a pointer.
* `BluetoothSerial::setPin` takes `(const char *, uint8_t)` and must run after
  `SerialBT.begin()` (see defect 7 above).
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
