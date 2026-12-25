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

## Author

**Nekuri Praveen Satyam Babu** ([@praveennekuri666](https://github.com/praveennekuri666))

Project author and maintainer.

## Status

| Part | State |
|---|---|
| Signal pipeline, fusion, logging, training script | working |
| Simulation interface (`dashboard/app.py`) | synthetic CSI screens, exact PRD layout |
| Live pipeline view (`dashboard/monitor.py`) | working; simulated or hardware source; phone / other-laptop read-only view via `tools/share_monitor.py` |
| Activity path: 7 classes incl empty room (heuristic + trained model) | working; reports `unknown` for posture until trained |
| Local alert + Windows toast + Telegram | chime tested; toast observed working; Telegram test delivered to a real chat; optional board B red LED / active buzzer on GPIO 6 driven by confirmed alerts (host path tested; firmware compiles clean 2026-12-25, **not yet flashed or run on hardware**) |
| Evaluation script (`software/evaluate.py`) | working; verified on fixtures |
| Ceiling radar over Bluetooth (Option H, selected - normal ESP32 → SPP → laptop) | host side needs no change (CSI port + Bluetooth Radar port); firmware `radar_bridge_bt.ino` compiles clean 2026-12-25 but is **not yet flashed or run on hardware**; laptop currently has no Bluetooth radio, so a USB dongle is required |
| Ceiling radar over Wi-Fi (Option C, alternative - normal ESP32 → UDP 5556) | host side tested (UDP listener + monitor option); firmware `radar_bridge_wifi.ino` and the UDP relay in `receiver_merged.ino` compile clean 2026-12-25 but are **not yet flashed or run on hardware** |
| Test suite (149 checks) | passing |
| Simulated end-to-end run (`run_sim.py`) | passing at 4x–40x speed |
| ESP32 firmware | all six sketches compiled clean 2026-12-25 (arduino-cli 1.6.1, esp32 core 3.3.12), including the classic-ESP32 `radar_bridge_wifi` / `radar_bridge_bt` and the board B GPIO 6 alert output in `receiver` / `receiver_merged`; **none flashed or run on hardware** |
| Hardware measurements | none yet; nothing purchased |

Versions, commands and the exact results behind the rows above are recorded in
`docs/verification.md`. A requirement-by-requirement audit of the 2.0 PRD,
including the gaps, is in `docs/prd-compliance.md`.

## Selected hardware layout — Option H (Bluetooth ceiling radar)

```
Board A (ESP32-S3)  ── Wi-Fi CSI ──►  Board B (ESP32-S3)  ── USB ──►  Laptop
transmitter.ino                       receiver.ino (CSI only)         CSI port
Ceiling: C1001 radar ── UART2 ──► classic ESP32 (board C, radar_bridge_bt.ino)
        ── Bluetooth Classic SPP ──► USB Bluetooth dongle ──► Laptop Radar port (outgoing COM)
```

| Board | Hardware | Firmware | Link to laptop |
|---|---|---|---|
| **A** | ESP32-S3-DevKitC-1 N16R8 | `firmware/transmitter` | none (power bank; SoftAP CSI source) |
| **B** | ESP32-S3-DevKitC-1 N16R8 | `firmware/receiver` | USB-C data cable → **CSI port** |
| **C** | classic ESP32-WROOM-32 DevKit | `firmware/radar_bridge_bt` | Bluetooth Classic SPP → USB dongle → **Radar port** |

* **C1001 → board C:** `VIN → VIN/5V`, `GND → GND`, `TX → GPIO16 (RX2)`,
  `RX → GPIO17 (TX2)`. Power board C from a regulated 5 V / 1 A USB adapter.
* **Pair once on Windows:** `ShadowSense-Radar`, PIN `1234`; use the **Outgoing**
  COM port Windows creates (e.g. `COM6`) as the monitor's **Radar port**.
* **A USB Bluetooth dongle is required** — this laptop reports no built-in
  Bluetooth radio.
* **Diagrams:** [`docs/option-bluetooth-circuit.png`](docs/option-bluetooth-circuit.png)
  and [`docs/option-bluetooth-3d.png`](docs/option-bluetooth-3d.png) (sources
  `.svg`); numbered wires and pairing steps in `docs/wiring.md` ("Option H").
* **On-board alert on board B:** wire a **red LED** (GPIO 6 → 330 Ω → LED
  anode, cathode → GND) or an **active buzzer** driven through an NPN
  transistor (never a bare buzzer straight from the pin) to GPIO 6. While the
  live monitor has a confirmed, unacknowledged alert and **Audible alert** is on,
  the host sends a 1 s heartbeat `ALERT` frame over board B's USB port and GPIO 6
  goes HIGH; it goes LOW on Acknowledge, when the alert clears, on session
  close, or after 3 s without a heartbeat. **Send test alert** pulses it for
  ~2 s in Hardware mode. See `docs/wiring.md` ("Alerts").
* **Fallbacks:** **Option B** (radar on board B's UART1, one USB cable — the
  quickest bench path) and **Option C** (ceiling radar over Wi-Fi UDP 5556).

## Quick start

```powershell
.\.venv\Scripts\python.exe tools\verify.py      # tests + simulation, one command
.\.venv\Scripts\python.exe run_sim.py           # headless, one 62 s scenario
.\.venv\Scripts\python.exe run_sim.py --accel 8 # same, faster
.\.venv\Scripts\python.exe run_sim.py --accel 20 --deterministic  # same packets every run
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py     # synthetic demo interface
.\.venv\Scripts\python.exe -m streamlit run dashboard/monitor.py # live pipeline view (this laptop only)
.\.venv\Scripts\python.exe tools\share_monitor.py                # live monitor + phone / other laptops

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

### Watch from a phone or another laptop

The monitor runs on the laptop that has the ESP32 plugged in. Start it with the
share script and open the link it prints:

```powershell
.\.venv\Scripts\python.exe tools\share_monitor.py                # laptop + same Wi-Fi
.\.venv\Scripts\python.exe tools\share_monitor.py --tunnel auto  # + public HTTPS link (mobile data)
.\.venv\Scripts\python.exe tools\share_monitor.py --tunnel ssh   # no install, no account: built-in OpenSSH + free relay
.\.venv\Scripts\python.exe tools\share_monitor.py --port 8502    # if 8501 is busy
```

* **On this laptop** (`http://localhost:8501`) you get every control: source,
  fusion sliders, recording, alert tests and reset.
* **On a phone or another laptop** — the `http://<laptop-ip>:8501` link on the
  same Wi-Fi, or the public link from a tunnel — the page is a **read-only live
  view** of the same engine the laptop is running. It shows the live status,
  metrics, charts and decision log, plays the alert chime on that device and
  can acknowledge, but cannot change the source, settings or recording. If no
  host has opened the control page yet, a viewer sees "waiting for the laptop"
  and never starts a source of its own.
* **"Anywhere" is not a cloud service.** The laptop must stay on and awake, the
  monitor window open, and the ESP32 plugged in. A `cloudflared`, `ngrok` or
  `ssh` link lives only while that window stays open; `tailscale funnel` keeps
  running in the background until `tailscale funnel reset`. A printed link is
  accepted only after it answers the monitor's health check, so a relay that
  is down is skipped.
* **Public link options.** With `--tunnel auto` the script tries installed
  tools in this order: `cloudflared`, `ngrok`, `tailscale`, `ssh`. No tunnel
  tool is installed by default. A quick Cloudflare tunnel needs no account:
  `winget install --id Cloudflare.cloudflared`, then `--tunnel cloudflared`.
  If you cannot install anything, `--tunnel ssh` uses the OpenSSH client that
  ships with Windows and relays through serveo.net (then localhost.run). On
  serveo's free tier the first visit shows a **Serveo Browser Warning** page:
  tap **Continue to Site** once and the live view opens. Free relay addresses
  are temporary, may be slow, and can rotate; restarting the script gives a
  fresh one. If Cloudflare's quick-tunnel hostnames do not resolve (an outage
  was reported in December 2026), `--tunnel ssh` still works with no account.
  Without any tunnel, `--tunnel auto` says so and the same-Wi-Fi link still
  works.
* If Windows asks, allow Python on **private** networks. The start-up banner
  prints the manual firewall rule for the port. Phones may need one tap on the
  page before the chime is allowed to play (browser autoplay rule). Anyone
  holding the tunnel link can watch, so treat it like a key and close the
  window when the demo is over.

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

Wiring at a glance: **Option H** (selected ceiling layout) is
`docs/option-bluetooth-circuit.png` with the 3D view
`docs/option-bluetooth-3d.png`; the bench fallback **Option B** with numbered
wires in the order they go on is `docs/connect-it.png` (vector source
`docs/connect-it.svg`). The bench simulation that mirrors Option B's pin map
runs in the Wokwi browser editor — see `simulation/wokwi/README.md`.

### Ceiling radar over Bluetooth (normal ESP32, Option H — selected layout)

This is the chosen ceiling setup: the radar lives on its own **normal ESP32**
(ESP32-WROOM-32 DevKit, Arduino board **ESP32 Dev Module**) at the ceiling and
streams straight to the laptop over **Bluetooth Classic SPP**. Boards A and B
stay ESP32-S3 CSI-only.

* Flash `firmware/radar_bridge_bt/radar_bridge_bt.ino` to the ceiling board
  (board C). Radar wires: **5V, GND, GPIO16 (RX2 ← radar TX), GPIO17 (TX2 →
  radar RX)**, powered from a 5 V / 1 A USB adapter. The sketch advertises as
  `ShadowSense-Radar` (PIN `1234`) and sends the same 16-byte `AA 55` radar
  frames at 5 Hz.
* Laptop: plug in a **USB Bluetooth dongle** (this laptop reports no built-in
  Bluetooth radio), pair `ShadowSense-Radar` once in Windows, then use the
  **Outgoing** COM port Windows creates (e.g. `COM6`).
* Monitor: **Hardware** mode → **CSI port** = board B's USB COM port (board B
  runs `receiver.ino`, CSI only), **Radar port** = the Bluetooth COM port.
  Boards A (`transmitter.ino`) and B are unchanged CSI-only ESP32-S3 boards;
  board B is not a relay and no router or firewall rule is involved.
* Circuit: [`docs/option-bluetooth-circuit.png`](docs/option-bluetooth-circuit.png);
  3D view: [`docs/option-bluetooth-3d.png`](docs/option-bluetooth-3d.png)
  (sources `.svg`); full steps in `docs/wiring.md` ("Option H").
* Status: the sketch compiles clean (2026-12-25, arduino-cli 1.6.1, esp32 core
  3.3.12) but is **not yet flashed or run on hardware**; the host needs no new
  code because it already accepts separate CSI and radar serial ports.
* **Three boards → three firmware files** (Option H): board A
  `firmware/transmitter/transmitter.ino`, board B
  `firmware/receiver/receiver.ino`, board C
  `firmware/radar_bridge_bt/radar_bridge_bt.ino` — see
  [`firmware/README.md`](firmware/README.md). The other sketches in `firmware/`
  are optional fallbacks (Option B/C).

### Ceiling radar over Wi-Fi (normal ESP32, Option C — alternative)

If Bluetooth pairing or range is a problem, the same classic ESP32 ceiling node
can send radar frames over Wi-Fi instead:

* Flash `firmware/radar_bridge_wifi/radar_bridge_wifi.ino` to a normal ESP32
  (ESP32-WROOM-32, board **ESP32 Dev Module**). Wiring is identical to Option H:
  **5V, GND, GPIO16 (RX2 ← radar TX), GPIO17 (TX2 → radar RX)** — UART2, because
  classic ESP32 UART1 pins are tied to flash. Power it from a 5 V USB adapter; it
  sends the same 16-byte `AA 55` radar frames on **UDP 5556** at 5 Hz.
* **Path 1 (board B relay):** leave `WIFI_SSID` as `ShadowSense-AP`, set
  `USE_LOCAL_RADAR = false` in `firmware/receiver_merged/receiver_merged.ino`,
  and let board B verify and relay the UDP frames on its USB cable beside CSI.
  Monitor: Hardware mode, Radar port = **none**.
* **Path 2 (direct to laptop):** join your home 2.4 GHz Wi-Fi, set `TARGET_IP`
  to the laptop's IPv4 (or leave it for broadcast), allow UDP 5556 through
  Windows Firewall, and pick Radar port = **Wi-Fi radar (UDP 5556)** in
  Hardware mode.

Numbered wires and the full diagram: `docs/wiring.md` ("Option C") and
`docs/wireless-radar-circuit.png` (source `.svg`). Status: the host UDP
listener and monitor option are tested; the firmware edits have **not** been
compiled or tried on real boards yet.

The simulator is scripted: idle → walking → sitting → **fall** → bending
(a look-alike) → walking. A correct run confirms the fall once, escalates the
look-alikes, and never confirms during bending.

## Continuous verification

`.github/workflows/verify.yml` runs `python tools/verify.py` on every push and
pull request — 149 checks plus the scripted simulation — on `windows-latest`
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
├── tools/share_monitor.py    live monitor + phone / other-laptop access (LAN + tunnel)
├── tests/                    149 checks: protocol, windowizer, fusion, activity, alerts, board alert output, logging, scoring, remote access, UDP radar
├── software/
│   ├── protocol.py           binary framing shared with the firmware
│   ├── sources.py            serial + UDP radar readers + scripted simulator
│   ├── signal_processing.py  filters, spectral features
│   ├── features.py           window → feature vector
│   ├── detector.py           CSI fall probability (heuristic or model)
│   ├── activity.py           seven-class activity labels (heuristic or model)
│   ├── fusion.py             cross-sensor decision state machine
│   ├── pipeline.py           windowizer + engine
│   ├── logger.py             CSV output, one folder per session
│   ├── alerts.py             generated confirmation chime + board B alert gate
│   ├── notifications.py      Windows toast + Telegram, best effort
│   ├── remote.py             operator check, LAN URL, tunnel helpers
│   ├── synthetic_csi.py      demo generator + classifier for dashboard/app.py
│   ├── train.py              trains the fall or seven-class activity model
│   └── evaluate.py           scores decisions against a label sheet
├── dashboard/
│   ├── app.py                simulation interface (synthetic CSI screens)
│   └── monitor.py            live engine view for simulated or real sources
├── firmware/
│   ├── transmitter/          board A: softAP + UDP flood
│   ├── receiver/             board B: CSI only (Option H) + GPIO 6 LED/buzzer alert output
│   ├── receiver_merged/      board B: CSI + radar, one USB cable (Option B); relays UDP 5556 (Option C); GPIO 6 alert output
│   ├── radar_bridge/         radar on its own ESP32-S3 (USB)
│   ├── radar_bridge_wifi/    ceiling radar on a normal ESP32 → Wi-Fi UDP 5556
│   └── radar_bridge_bt/      ceiling radar on a normal ESP32 → Bluetooth Classic SPP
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

1. **Order the C1001, both ESP32-S3 boards and the classic ESP32 (board C)
   today**, plus a USB Bluetooth dongle and a 5 V / 1 A USB adapter for the
   Option H ceiling node. Nothing on this list can start before they arrive.
2. Compile-check the firmware while waiting: `tools\verify.py --firmware`.
3. Radar working first — it is the only sensor that reports a fall directly.
4. CSI second, with a hard cutoff. If it misses, ship radar-only and say so.
