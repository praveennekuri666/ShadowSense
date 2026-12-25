# Wiring and bring-up

**Selected layout: Option H** — ceiling C1001 radar on a classic ESP32 streaming
over Bluetooth Classic SPP to the laptop, while boards A and B do Wi-Fi CSI
only.

* Circuit on one page: [`option-bluetooth-circuit.png`](option-bluetooth-circuit.png)
  — source [`option-bluetooth-circuit.svg`](option-bluetooth-circuit.svg).
* 3D view: [`option-bluetooth-3d.png`](option-bluetooth-3d.png) — source
  [`option-bluetooth-3d.svg`](option-bluetooth-3d.svg).
* Option H steps and wiring table: **"Option H"** below.

Bench fallback **Option B** (radar on board B, one USB cable):
[`circuit.png`](circuit.png) and numbered wires in
[`connect-it.png`](connect-it.png) (sources `.svg`), **"Option B"** below.
Option C (ceiling radar over Wi-Fi UDP 5556) is kept as the Wi-Fi alternative.

Three devices plus the laptop, and one radar layout is selected: **H** (ceiling
classic ESP32 over Bluetooth). Also documented here: **A** (radar on its own
board), **B** (radar on board B, one board/one cable — bench fallback) and **C**
(ceiling classic ESP32 over Wi-Fi — alternative). For a short deadline before
the dongle or board C arrives, Option B is the shortest path; the selected
ceiling build is Option H.

## Option H connect it — four wires, in this order (power off)

Only board C (classic ESP32 at the ceiling) is wired to the radar. The radar's
own header is labelled on the module; GPIO16/17 are the **RX2/TX2** pins on most
classic ESP32 DevKit boards.

| # | From board C | To | Wire | Carries |
|---|---|---|---|---|
| 1 | **VIN / 5V** (board powered from 5 V / 1 A USB adapter) | radar **VIN** | red | 5 V regulated. **Never 3V3.** ≤ 100 mA. |
| 2 | **GND** | radar **GND** | black | common ground; without it the radar reads zeros |
| 3 | **GPIO16 (RX2)** | radar **TX** | green | radar → board, 115200 8N1 |
| 4 | **GPIO17 (TX2)** | radar **RX** | yellow | board → radar: fall mode + mount height |

Optional: 100 µF capacitor across radar VIN/GND if the ceiling supply wires are
long. TX and RX cross on purpose. Boards A and B have **no radar wires**: board
A runs `transmitter.ino` from a power bank; board B runs `receiver.ino` (CSI
only) over USB-C to the laptop. The laptop needs a **USB Bluetooth dongle**
paired to `ShadowSense-Radar` (PIN `1234`); its outgoing COM port is the
monitor's **Radar port**.

For the step-by-step build — shopping list, full pin connections, toolchain
install, flashing, pairing and the bring-up ladder — see
[`hardware-build-guide.md`](hardware-build-guide.md). This file explains the
design and the pin choices.

## Option A — radar on its own board (three boards)

```
 Board A (ESP32-S3)                    Board B (ESP32-S3)
 SoftAP + UDP flood  ──── 802.11 ────► STA + promiscuous + CSI
                                             │ USB  (CSI frames)
                                             ▼
                                          Laptop
 Radar C1001 ─── UART ───► ESP32-S3 #3 (radar_bridge)
                     │
                     └── USB (radar frames) ──► Laptop
```

Three boards, three USB ports, three power sources. Use this only if you
already have a third ESP32.

## Option B — one board, one cable (bench fallback)

Bench fallback when board C or the Bluetooth dongle is not available. Wiring
and pin positions match `connect-it.png` (six numbered wires including the
optional LED; the four radar wires are 5V, G, GPIO4, GPIO5).

```
 Board A (ESP32-S3)                    Board B (ESP32-S3)
 SoftAP + UDP flood  ──── 802.11 ────► STA + promiscuous + CSI
                                              │ UART1 (GPIO4/5)
                                              │
                                     C1001 radar (5 V)
                                              │ USB  (CSI + radar frames)
                                              ▼
                                           Laptop
```

Flash `firmware/receiver_merged/receiver_merged.ino` to board B. Both frame
types leave on the same serial port and the host routes them by frame type, so
in the dashboard choose **Radar port = none** — the radar still arrives.

This needs no third MCU and no USB-TTL adapter, which is why it is the shorter
path to a working demo.

## Option C — ceiling radar on a classic ESP32 (Wi-Fi alternative)

For the ceiling mount, use a **normal ESP32** (ESP32-WROOM-32 DevKit, Arduino
board **ESP32 Dev Module**), not an ESP32-S3. It costs less than an S3 and has
everything this node needs: one UART for the radar, Wi-Fi, and a 5 V pin from
USB. Flash `firmware/radar_bridge_wifi/radar_bridge_wifi.ino` to it. The radar
sits at the ceiling with this board and a 5 V USB adapter; the board reads the
radar over UART2 and sends the same 16-byte `AA 55` radar frames on **UDP 5556**
at 5 Hz. The CSI pair (boards A and B) is unchanged. See the diagram:
[`wireless-radar-circuit.png`](wireless-radar-circuit.png).

### Wiring — C1001 to classic ESP32

| C1001 | Classic ESP32 | Note |
|---|---|---|
| VIN | **VIN / 5V** pin (board USB-powered) or regulated 5 V rail | **never** 3V3; ≤ 100 mA |
| GND | GND | common ground is mandatory |
| TX | **GPIO 16** (RX2 / UART2 RX) | radar → board, 115200 8N1 |
| RX | **GPIO 17** (TX2 / UART2 TX) | board → radar: fall mode + mount height |

GPIO 16 and 17 are the pins labelled **RX2 / TX2** on most classic ESP32
DevKit boards. They are **not** the ESP32-S3 pins: do not copy GPIO 4/5 from the
S3 sketches. If your board does not break out GPIO 16/17, change
`RADAR_RX_PIN` and `RADAR_TX_PIN` in `radar_bridge_wifi.ino`.

Power the radar from a regulated **5 V / 1 A** USB adapter (a power bank works
for a test, an adapter is better for a ceiling install). Add a 100 µF capacitor
across the radar's 5 V and GND if the cable is long. Put the radar on a
**non-metal** bracket, facing straight down, and set `INSTALL_HEIGHT_CM` in the
sketch to the measured ceiling height.

### Flash the ceiling board

Arduino IDE: Board **ESP32 Dev Module**, Serial Monitor **115200** baud. Or:

```powershell
arduino-cli compile --fqbn "esp32:esp32:esp32" firmware/radar_bridge_wifi
arduino-cli upload  --fqbn "esp32:esp32:esp32" -p COM5 firmware/radar_bridge_wifi
```

For the direct-to-laptop path, copy `wifi_config.example.h` to `wifi_config.h`
in the same folder (git-ignored) and fill in:

| `wifi_config.h` define | Use |
|---|---|
| `SHADOWSENSE_WIFI_SSID`, `SHADOWSENSE_WIFI_PASS` | your 2.4 GHz Wi-Fi network; without `wifi_config.h` the sketch uses board A's `ShadowSense-AP` (Path 1) |
| `SHADOWSENSE_RADAR_TARGET_IP` | the laptop's IPv4 address (for example `192.168.0.111`); `""` = subnet broadcast |

Other constants at the top of `radar_bridge_wifi.ino`:

| Constant | Use |
|---|---|
| `RADAR_UDP_PORT` | `5556` (matches the receiver and monitor) |
| `INSTALL_HEIGHT_CM` | your measured ceiling height in cm |

### Path 1 — ceiling → receiver board → laptop (recommended)

The laptop keeps its single USB cable and the monitor needs no UDP setting.

1. Board A: flash `transmitter.ino` as before; power it first so its
   `ShadowSense-AP` SoftAP (channel 6) exists.
2. Ceiling classic ESP32: keep `WIFI_SSID = "ShadowSense-AP"`,
   `WIFI_PASS = "shadowsense"`, `TARGET_IP = ""`; flash and power it from the
   5 V adapter.
3. Board B: in `receiver_merged.ino` set **`USE_LOCAL_RADAR = false`** (the
   radar is no longer wired to board B), flash, and plug it into the laptop.
   Board B joins board A's AP for CSI, listens on UDP 5556, checks each frame's
   sync word, type, length and CRC, then writes it to USB beside the CSI frames.
   If you leave `USE_LOCAL_RADAR = true` with no radar wired, it waits 8 s for
   the local radar and then falls back to UDP, so wireless still works after a
   slower boot.
4. In the monitor choose **Hardware** mode and **Radar port = none**: CSI and
   radar both arrive on board B's USB port.

Power order: board A first, then the ceiling node, then board B. The extra
wireless traffic is tiny (16 bytes × 5 Hz) compared with the 100 Hz CSI flood.

### Path 2 — ceiling → laptop directly (no receiver relay)

Use this when board B is not in range of the ceiling or you want the radar
independent of the CSI boards.

1. Ceiling classic ESP32: copy `wifi_config.example.h` to `wifi_config.h` and
   set `SHADOWSENSE_WIFI_SSID` / `SHADOWSENSE_WIFI_PASS` to your home 2.4 GHz
   Wi-Fi. Set `SHADOWSENSE_RADAR_TARGET_IP` to the laptop's IPv4 address (find
   it with `ipconfig`; `""` = subnet broadcast). Flash the ceiling board.
2. Laptop: allow UDP 5556 through Windows Firewall on the private profile
   (or accept the prompt the first time). The Ethernet/Wi-Fi network must also
   be set to **Private**:

   ```powershell
   netsh advfirewall firewall add rule name="ShadowSense radar UDP" dir=in action=allow protocol=UDP localport=5556 profile=private
   ```

3. Monitor: **Hardware** mode, **CSI port** = board B's USB port, **Radar port
   = "Wi-Fi radar (UDP 5556)"**. Board A and board B keep doing CSI only; the
   monitor reads radar frames straight from UDP 5556.

Caveats: the router must allow client-to-client traffic (disable AP/client
isolation); the ceiling needs 2.4 GHz Wi-Fi coverage; if the laptop's DHCP
address changes, update `TARGET_IP` or use a DHCP reservation. CSI still comes
from boards A and B over their own SoftAP and board B's USB cable; only the
radar takes this direct Wi-Fi path.

## Option H — ceiling radar over Bluetooth (classic ESP32, direct to laptop)

This is the laptop-direct option without Wi-Fi: the ceiling classic ESP32
(board C) reads the radar on UART2 and sends the same 16-byte `AA 55` radar
frames over **Bluetooth Classic SPP** (`BluetoothSerial`) at 5 Hz. The laptop
needs a **USB Bluetooth dongle** (this machine currently reports no built-in
Bluetooth radio). Boards A and B stay on CSI only — board B's USB cable no
longer carries radar frames, and no router or firewall rule is involved.

Full diagram: [`option-bluetooth-circuit.png`](option-bluetooth-circuit.png)
(source `.svg`) and 3D view:
[`option-bluetooth-3d.png`](option-bluetooth-3d.png) (source `.svg`).

### Wiring — C1001 to classic ESP32 (board C)

Same four wires as Option C. Only a classic ESP32 has Bluetooth Classic SPP;
the ESP32-S3 (boards A and B) has BLE only.

| C1001 | Classic ESP32 (board C) | Note |
|---|---|---|
| VIN | **VIN / 5V** pin (board USB-powered) or regulated 5 V rail | **never** 3V3; ≤ 100 mA |
| GND | GND | common ground is mandatory |
| TX | **GPIO 16** (RX2 / UART2 RX) | radar → board, 115200 8N1 |
| RX | **GPIO 17** (TX2 / UART2 TX) | board → radar: fall mode + mount height |

Power board C from a regulated **5 V / 1 A USB adapter**; the radar draws from
the board's 5 V pin (add a 100 µF capacitor across radar VIN/GND if the supply
wires are long). Set `INSTALL_HEIGHT_CM` in the sketch to the measured ceiling
height and mount the radar facing straight down on a non-metal bracket.

### Flash and pair

1. Flash `firmware/radar_bridge_bt/radar_bridge_bt.ino` to board C (Arduino
   board **ESP32 Dev Module**, FQBN `esp32:esp32:esp32`):

   ```powershell
   arduino-cli compile --fqbn "esp32:esp32:esp32" firmware/radar_bridge_bt
   arduino-cli upload  --fqbn "esp32:esp32:esp32" -p COM5 firmware/radar_bridge_bt
   ```

2. Power board C from the 5 V adapter and plug the USB Bluetooth dongle into
   the laptop. In Windows: **Settings → Bluetooth & devices → Add device →
   Bluetooth → `ShadowSense-Radar`**. Enter PIN **`1234`** if Windows asks.
3. Open **More Bluetooth options → COM Ports**. Windows creates an **Outgoing**
   port for the paired device (for example `COM6`). Always use the port Windows
   shows — the number can differ per laptop and dongle.
4. Board A: `transmitter.ino`; board B: `receiver.ino` (CSI only, no radar
   code), plugged into the laptop by USB. Board B does **not** need
   `receiver_merged.ino` for this option. Optional fall alert: wire a red LED
   (GPIO 6 → 330 Ω → LED anode, cathode → GND) or an active buzzer via an NPN
   transistor to board B's GPIO 6 — see **"Alerts"** below.
5. Monitor: **Hardware** mode → **CSI port** = board B's USB COM port;
   **Radar port** = the Bluetooth outgoing COM port (e.g. `COM6`). Two serial
   ports, no other setting.

Serial Monitor on board C at 115200 prints `# Bluetooth SPP 'ShadowSense-Radar' ready`
and then `# bt=ready client=1 name=ShadowSense-Radar radar=1 sent=… seq=…`.

Caveats: Bluetooth Classic range is roughly 10 m in open air, often less through
a ceiling or floor; pairing is per dongle/laptop and Windows assigns the COM
number. Bluetooth shares 2.4 GHz with Wi-Fi, but 16 bytes at 5 Hz is negligible
traffic. `radar_bridge_bt.ino` **compiles clean** (2026-12-25, arduino-cli
1.6.1, esp32 core 3.3.12) but has **not** been flashed or run on hardware here.

## Pin map

### C1001 → ESP32-S3 (board B)

| C1001 | ESP32-S3 | Note |
|---|---|---|
| VIN | 5 V (external rail) | **Never** the 3V3 pin |
| GND | GND | Common ground is mandatory |
| TX | GPIO 4 (UART1 RX) | 115200 8N1 |
| RX | GPIO 5 (UART1 TX) | optional if you only read |

GPIO 4 and 5 are safe on the S3: the strapping pins are 0, 3, 45 and 46.
Do not connect 5 V logic to a GPIO — check the module's output level first.

### Alerts — optional red LED or buzzer on receiver board B (GPIO 6)

Board B (`firmware/receiver/receiver.ino` for Option H, or `receiver_merged.ino`
for Option B/C) drives **GPIO 6** from a host→board `ALERT` frame sent over the
same USB serial port that carries CSI (frame type `0x04`, 1-byte payload; see
`software/protocol.py`).

| Part | Wiring to board B | Note |
|---|---|---|
| **Red LED** (simplest) | GPIO 6 → **330 Ω** → LED anode; LED cathode → GND | Active HIGH, about 5 mA from a 3.3 V GPIO. Check the LED polarity (long leg = anode, flat side = cathode). |
| **Active buzzer, 3-pin module** | `I/O` (or `S`) → GPIO 6; `VCC` → 3V3 or 5 V as the module requires; `GND` → GND | Use an **active** buzzer module (one that has its own driver/transistor). A passive piezo disc clicks instead of sounding. |
| **Bare 5 V active buzzer** | GPIO 6 → **1 kΩ** → NPN base (S8050 / 2N2222); emitter → GND; collector → buzzer −; buzzer + → 5 V. Add a 1N4148 flyback diode across the buzzer (cathode to +5 V) if it is magnetic. | **Never** connect a bare buzzer directly to the GPIO — it can draw more current than the pin can source. |
| Status LED | GPIO 7 → 330 Ω → LED anode; cathode → GND | Only blinks while board B joins the AP; **not** the fall alarm. |
| Button (reserved) | GPIO 8 → GND | Not fitted; future acknowledge/reset, uses internal pull-up. |

Behaviour:

* **Confirmed, unacknowledged fall → ON.** The monitor writes an `ALERT ON`
  frame on board B's USB (CSI) port and repeats it every **1 s** as a heartbeat.
  GPIO 6 stays HIGH (steady LED; continuous buzzer tone).
* **Acknowledge, alert cleared, session close, or switching source → OFF**
  (`ALERT OFF` frame, and on close in `SerialSource.close()`).
* **Fail-safe timeout:** if board B hears no ON heartbeat for **3 s** (USB
  unplugged, laptop closed/crashed, monitor stopped), it drops GPIO 6 LOW by
  itself.
* **Send test alert** in the monitor sidebar pulses GPIO 6 for about 2 s when
  Hardware mode has board B's CSI port open — use it to check the wiring before
  a real fall. Simulated runs never drive the board, and remote viewers cannot
  write to board B (only the operator laptop sends ALERT frames).
* Status line on board B's Serial Monitor now ends with `alarm=0` or `alarm=1`
  (`# csi=... dropped=... alarm=0`). Board B's own Serial Monitor and the
  monitor's Radar port are different ports in Option H.
* If the buzzer switching current makes board B reset or the LED is dim, fix the
  driver/supply first: use the transistor or module above, a data-grade USB
  cable, and a powered hub if needed. Never put 5 V on GPIO 6.
* Firmware note: the GPIO 6 output and ALERT parser in `receiver.ino` /
  `receiver_merged.ino` compile clean (2026-12-25, arduino-cli 1.6.1, esp32
  core 3.3.12) but have **not been flashed or run on hardware** here. The
  host-side framing and serial write are covered by the test suite.

## Power

* Radar on a **regulated 5 V supply** (5 V/1 A is plenty). ESP32 3V3 cannot
  feed it.
* Board A can run from a power bank; only board B needs the laptop.
* If the radar resets when another load (for example an optional buzzer) fires,
  the supply is sagging — add a
  100 µF capacitor across the radar's 5 V and GND. If board B resets when its
  own buzzer sounds, use the NPN/module driver above and a powered USB hub or
  shorter cable.

## Radio setup

* Board A runs `WiFi.softAP("ShadowSense-AP", "shadowsense", 6)` and sends a
  20-byte UDP packet to `192.168.4.255:5555` every 10 ms.
* Board B joins that AP as a station, then enables promiscuous mode and CSI.
  It must stay associated or its radio leaves the channel.
* Stay on one channel. Changing channel mid-run invalidates a dataset.

## Flashing

Arduino IDE 2.x with ESP32 core 3.x, or `arduino-cli`.

1. **Board:** "ESP32S3 Dev Module".
2. **USB CDC On Boot: Enabled** — otherwise `Serial` goes to UART0 and the USB
   port stays silent. This is the single most common "dead board".
3. **Flash Size:** match the board (16 MB for N16R8), PSRAM: OPI.
4. Flash `firmware/transmitter/transmitter.ino` to board A, power it from a
   bank, then flash board B.

With `arduino-cli` instead of the IDE:

```powershell
arduino-cli core install esp32:esp32

# The DFRobot library is not in the Arduino library index, so install the zip.
Invoke-WebRequest -Uri https://github.com/DFRobot/DFRobot_HumanDetection/archive/refs/heads/master.zip -OutFile dfrobot.zip
arduino-cli config set library.enable_unsafe_install true
arduino-cli lib install --zip-path dfrobot.zip

arduino-cli compile --fqbn "esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M" firmware/receiver_merged
arduino-cli upload  --fqbn "esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M" -p COM5 firmware/receiver_merged
```

`python tools/verify.py --firmware` runs the compile step for every sketch.

## The radar API (verified, not guessed)

The bridge uses the calls from `DFRobot_HumanDetection` V1.0. There is **no**
`getPresenceState()` / `getFallState()` / `getMotionState()`:

| What you want | Call |
|---|---|
| presence | `radar.dmHumanData(radar.eExistence)` |
| motion | `radar.dmHumanData(radar.eMotion)` |
| fall asserted | `radar.getFallData(radar.eFallState) == 1` |
| stopped moving | `radar.getFallData(radar.estaticResidencyState)` (not sent yet) |
| enter fall mode | `radar.configWorkMode(radar.eFallingMode)` — **required** |
| mount height | `radar.dmInstallHeight(cm)` |

If your installed release differs, compare against the example that ships with
the library (`File → Examples → DFRobot_HumanDetection`). Do not guess: a wrong
call compiles fine or fails silently, and a radar returning zeros looks exactly
like a quiet room.

## Sanity checks before trusting any data

Run these in order. Each one isolates a layer, so a failure tells you where the
problem is instead of "it doesn't work".

| # | Check | Pass looks like |
|---|---|---|
| 1 | Radar alone, its own example sketch | presence changes when you walk in |
| 2 | `python tools/verify.py --firmware` | every sketch compiles |
| 3 | Receiver only, dashboard Hardware mode | "Packets" climbs by ~100/s |
| 4 | Wave a hand between the boards | subcarrier profile and movement chart move |
| 5 | Add the radar to the merged sketch | `radar_fall` flips when you press the module's fall test |
| 6 | Stand still 30 s | movement settles near baseline, no alerts |
| 7 | Source errors stay empty | no CRC or port messages |
| 8 | Ceiling node only (Option C), Serial Monitor at 115200 | `# wifi=up ip=… target=…:5556 radar=1 sent=…`, then on board B `udp_radar` climbs by ~5/s |
| 9 | Bluetooth ceiling node (Option H), Serial Monitor at 115200 | `# bt=ready client=1 name=ShadowSense-Radar radar=1 sent=…`, and monitor Radar port = Bluetooth COM shows radar frames |

If packets arrive but never form windows, the timestamps are wrong — check the
receiver's `millis()` and that no other program holds the port.

## Mounting the radar

DFRobot's fall mode assumes an **overhead** mount facing down. Their functional
test used 2.7 m height and reported roughly a 4 m detection diameter — not the
11 m headline figure.

* Fix the height and record it; `INSTALL_HEIGHT_CM` in the sketch must match.
* Keep fans, curtains and swinging cables out of the cone. Moving cloth is the
  classic false trigger.
* Mark the floor area on the test room so participants step into the same spot.

## Known unknowns

Untested until hardware arrives, in order of how much they could cost you:

1. `radar.begin()` succeeding on this module revision at 115200.
2. Sustained CSI capture + UART read + USB streaming in one firmware at ~100 Hz.
3. Serial throughput at 921600 with ~140-byte frames — the merged sketch shares
   that cable with radar frames.
4. Whether the radar's `eMotion` scale matches 0–255. If it is 0–100 the value
   is still monotonic, so fusion is unaffected; only the dashboard label is.
