# Wiring and bring-up

The whole circuit on one page: [`circuit.png`](circuit.png) — source
[`circuit.svg`](circuit.svg). It shows Option B (board A, board B with the
radar on the same USB cable, LED, optional pins, power).

For the bench, with the numbered wires: [`connect-it.png`](connect-it.png) —
source [`connect-it.svg`](connect-it.svg).

## Connect it — six wires, in this order (power off)

Only board B is wired. Pin positions are the ESP32-S3-DevKitC-1 left header
(J1), USB sockets at the bottom; the radar's own header is labelled on the
module.

| # | From board B | To | Wire | Carries |
|---|---|---|---|---|
| 1 | **5V** — left header, 2nd from bottom | radar **VIN** | red | 5 V from the USB cable. **Never 3V3.** |
| 2 | **G** — left header, bottom pin | radar **GND** | black | common ground; without it the radar reads zeros |
| 3 | **GPIO4** — 4th pin from the top | radar **TX** | green | radar → board, 115200 8N1 |
| 4 | **GPIO5** — 5th pin from the top | radar **RX** | yellow | board → radar: fall mode + mount height |
| 5 | **GPIO7** — 7th pin from the top | 330 Ω → LED anode; LED cathode → G | orange | join indicator, not a fall alarm |
| 6 | **USB** socket (native, not UART) | laptop | — | CSI + radar frames, 921600 |

TX and RX cross on purpose. Swapped wires look exactly like a dead radar.

Board A has no jumper wires: flash `transmitter.ino`, unplug it, run it from a
power bank. Power A before B, because B joins A's AP at boot.

For the step-by-step build — shopping list, full pin connections, toolchain
install, flashing and the bring-up ladder — see
[`hardware-build-guide.md`](hardware-build-guide.md). This file explains the
design and the pin choices.

Three devices, one laptop. There are **two ways to wire the radar**, and for a
short deadline the second is better.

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

## Option B — one board, one cable (recommended)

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

### Alerts

The shipped firmware does **not** drive a buzzer or an external LED. Alerting is
host-side: laptop chime, Windows toast and Telegram (`software/notifications.py`).
The GPIO 7 LED on the receiver sketches is only a "joining the AP" indicator.

The pins below are reserved if a hardware alarm is added later; nothing else
uses them.

| Part | Pin | Note |
|---|---|---|
| Buzzer (optional, not fitted) | GPIO 6 | 5 V buzzer via NPN transistor; do not drive from the pin |
| LED | GPIO 7 + 330 Ω | status indicator (the receiver sketches blink it while joining) |
| Button (optional, not fitted) | GPIO 8 → GND | future acknowledge/reset, uses internal pull-up |

## Power

* Radar on a **regulated 5 V supply** (5 V/1 A is plenty). ESP32 3V3 cannot
  feed it.
* Board A can run from a power bank; only board B needs the laptop.
* If the radar resets when another load (for example an optional buzzer) fires,
  the supply is sagging — add a
  100 µF capacitor across the radar's 5 V and GND.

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
