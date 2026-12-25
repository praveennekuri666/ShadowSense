# Hardware build guide — from boxes to first alert

This is the complete physical build for the **selected Option H layout**: what to
buy, how to wire it, how to flash **three** boards (A, B, C), pair the laptop's
USB Bluetooth dongle, and the order to test in so a failure points at one layer
instead of "it doesn't work".

Read `wiring.md` for the design rationale and `BOM.md` for the budget. This file
is the build procedure. Option B (radar on board B, one USB cable) is kept here
as the bench fallback if board C or the dongle is delayed.

**There is no code to install on the radar.** The C1001 is a UART sensor with its
own firmware. Boards A and B are ESP32-S3 (Wi-Fi CSI only); board C is a classic
ESP32 at the ceiling (radar → Bluetooth Classic SPP) — the ESP32-S3 has BLE
only and cannot run the Bluetooth ceiling sketch.

---

## 1. What to buy

Prices checked 24 Nov 2026; confirm at checkout. Indian stock of the C1001 is
thin, so order it first and in the same order as the boards.

| # | Part | Qty | Indicative price | Notes |
|---|---|---|---|---|
| 1 | **DFRobot C1001 60 GHz mmWave** (SEN0623) | 1 | ₹2,849 FabToLab (in stock) / ₹3,779 element14 | The only part that reports fall state. **Do not substitute a 24 GHz LD2410** — it has no fall output. |
| 2 | **ESP32-S3-DevKitC-1, N16R8** (16 MB flash, 8 MB OPI PSRAM) | 2 | ₹885 + 18% GST ≈ ₹1,044 each (compoindia) | Must be the **S3**, with native USB and **pre-soldered headers**. Identical boards. |
| 3 | USB-C **data** cables | 2 | ₹150–250 each | One for board B → laptop, one for board A → power bank. Charge-only cables are the #1 "dead board". |
| 4 | Female–female Dupont jumpers, 20 cm | 6–10 | ₹100 | The radar has male header pins, the ESP32 has female headers. |
| 5 | 5 V USB power bank or phone charger (≥1 A) | 1 | ₹0 if you own one | Powers board A. No laptop needed for board A. |
| 6 | 5 mm **red** LED + 330 Ω resistors (optional) | 1–2 LEDs, 2 resistors | ₹20 | GPIO 6 = **fall-alert LED** (and/or buzzer driver); GPIO 7 = "joining the AP" status LED. Both through 330 Ω to GND. |
| 7 | 100 µF electrolytic capacitor (optional) | 1 | ₹10 | Across the radar's 5 V/GND only if it resets when Wi-Fi transmits. |
| 8 | Radar mount for a 2.7 m ceiling, non-metal | 1 | ₹150–400 | Bracket/boom arm + tape. Radar must face straight down, cone unobstructed. |
| 9 | Fall mat | 1 | ₹0–800 | Safety, not electronics. A mattress or thick mat works. |
| 10 | **Classic ESP32-WROOM-32 DevKit** (Arduino board **ESP32 Dev Module**), pre-soldered headers | 1 | ₹400–650 | **Board C**, Option H ceiling node. Must be **classic ESP32** for Bluetooth Classic SPP — not an ESP32-S3 (BLE only). |
| 11 | **USB Bluetooth dongle** (Bluetooth 4.0/5.x, Classic SPP / Windows COM ports) | 1 | ₹300–700 | Required — this laptop reports no built-in Bluetooth radio. |
| 12 | 5 V / 1 A USB adapter + USB cable for board C | 1 | ₹0 if owned, else ₹200–400 | Ceiling node power. |
| 13 | **Active buzzer** + NPN transistor driver (optional, alternative to the red LED) | 1 | ₹30–80 | Active buzzer module (3-pin, driver on board) **or** bare 5 V active buzzer + S8050/2N2222 + 1 kΩ base resistor + 1N4148 diode. Powered buzzer on board B GPIO 6. Not in the totals below. |

**Expected total:** ₹5,400–6,200 for the hybrid kit, **plus ≈₹700–1,700 for
Option H** (board C, dongle, 5 V adapter) → roughly **₹6,100–7,900** including
shipping. That can exceed the ₹7,000 cap; see `BOM.md`.

### Do not buy

* **LD2410 / 24 GHz presence sensor** — detects presence, not falls.
* **USB-TTL adapter** — not needed for Option H (radar is on board C's UART2) or
  Option B (radar shares board B's USB cable).
* **ESP32-CAM or any camera** — the project is camera-free by design.
* **Passive piezo disc or a bare 5 V buzzer without a driver** — a GPIO cannot
  supply the current of a bare buzzer, and a passive disc only clicks on DC.
  Use a red LED + 330 Ω, an **active** buzzer module, or an NPN transistor
  driver. Do not buy a relay board; the only on-board output is board B's
  GPIO 6 LED/buzzer.
* **ESP32-S3 "Mini" or header-less clones** — pin names and PSRAM options differ,
  and the verified FQBN will not match.
* **An ESP32-S3 as board C** — it has BLE only; `BluetoothSerial` / SPP will not
  work. Board C must be a classic ESP32-WROOM-32.
* **A BLE-only Bluetooth dongle** — the ceiling node uses Bluetooth Classic SPP;
  pick a dongle that advertises Classic / Windows Bluetooth COM-port support.

### Check on arrival

1. Radar box contains the module **and a loose 6-pin male header**. The header
   must be soldered to the module before wiring — if you cannot solder, ask the
   seller for a pre-soldered unit.
2. Both ESP32-S3 boards (A and B) have headers already soldered and a USB-C port
   labelled `USB` (native), not only `UART`.
3. Board C is a classic ESP32-WROOM-32 DevKit with headers and a USB port (USB-C
   or micro-USB depending on the clone), and the package says ESP32, not S3.
4. The USB Bluetooth dongle is detected by Windows (Settings → Bluetooth &
   devices) and a Bluetooth icon appears in the taskbar.
5. All USB cables transfer data, not just power.

---

## 2. The circuit (Option H — selected layout)

Three boards: A and B are ESP32-S3 CSI-only; C is a classic ESP32 at the ceiling
with the radar, streaming to the laptop over Bluetooth Classic SPP.

```
 Board A (ESP32-S3)                      Board B (ESP32-S3)
 transmitter.ino                         receiver.ino
 powered by power bank                   powered by laptop USB-C
       │                                       │
       │ 2.4 GHz Wi-Fi, AP "ShadowSense-AP"    │
       └──────────────  ~~~~~~~~~~~~~~  ───────┘
                                               │ USB-C (CSI frames only, 921600)
                                               ▼
                                            Laptop  ◄── USB Bluetooth dongle
                                               ▲
                                               │ Bluetooth Classic SPP
                                               │ "ShadowSense-Radar", PIN 1234
                                         Classic ESP32 (board C)
                                         radar_bridge_bt.ino
                                         5 V / 1 A USB adapter
                                               │ 5V  ──────────► C1001 VIN
                                               │ GND ──────────► C1001 GND
                                               │ GPIO16 (RX2) ◄── C1001 TX
                                               │ GPIO17 (TX2) ──► C1001 RX
                                               ▼
                                          ceiling, radar faces down
```

Only board C is wired to the radar. Board A is a battery-powered Wi-Fi beacon;
board B plugs into the laptop by USB and captures CSI only. Full diagram:
`docs/option-bluetooth-circuit.png`; 3D view: `docs/option-bluetooth-3d.png`.

### 2.1 C1001 → board C (classic ESP32, ceiling)

| C1001 pin | Board C pin | Wire direction | Note |
|---|---|---|---|
| **VIN** | **VIN / 5V** | board → radar | Regulated 5 V. **Never 3V3.** Radar draws ≤100 mA. |
| **GND** | **GND** | common | Mandatory. Without it the UART floats and reads zeros. |
| **TX** | **GPIO 16** | radar → board | 115200 8N1. UART2 RX (`RX2`) in the sketch. |
| **RX** | **GPIO 17** | board → radar | Needed: the sketch sends `configWorkMode(eFallingMode)` and the mount height. UART2 TX (`TX2`). |
| IO1 | — | — | 3.3 V fall-level output; unused. |
| IO2 | — | — | 3.3 V presence-level output; unused. |

TX and RX **cross**. GPIO 16 and 17 are labelled **RX2 / TX2** on most classic
ESP32 DevKit boards. They are **not** the ESP32-S3 pins — do not copy GPIO 4/5
from the S3 sketches. If your board does not break out GPIO 16/17, change
`RADAR_RX_PIN` and `RADAR_TX_PIN` in `radar_bridge_bt.ino`.

Power board C from a regulated **5 V / 1 A USB adapter**; the radar draws from
board C's 5 V pin. Add a 100 µF capacitor across radar VIN/GND if the ceiling
supply wires are long.

The module's pins are labelled on the silkscreen. Read the labels rather than
counting from an end — pin order has varied between batches.

### 2.2 Bench fallback — Option B (radar on board B, one USB cable)

If board C or the dongle has not arrived, wire the radar straight to board B and
flash `receiver_merged.ino`. This is the fastest bench path; the host uses
**Radar port = none**.

| C1001 pin | Board B pin | Wire direction | Note |
|---|---|---|---|
| **VIN** | **5V** | board → radar | USB VBUS. **Never 3V3.** Radar draws ≤100 mA. |
| **GND** | **GND** | common | Mandatory. Without it the UART floats and reads zeros. |
| **TX** | **GPIO 4** | radar → board | 115200 8N1. UART1 RX in `receiver_merged.ino`. |
| **RX** | **GPIO 5** | board → radar | Sends `configWorkMode(eFallingMode)` and the mount height. |

Do **not** flash `receiver_merged.ino` for Option H: board B must run plain
`receiver/receiver.ino` (CSI only). See `docs/wiring.md` ("Option B") and
`docs/connect-it.png` for the bench fallback.

### 2.3 Board B alert output — red LED or buzzer on GPIO 6

Board B (`receiver.ino` for Option H, or `receiver_merged.ino` for Option B/C)
drives **GPIO 6** HIGH while the live monitor has a confirmed, unacknowledged
fall; it goes LOW on Acknowledge, when the alert clears, on session close, or
after 3 s with no host heartbeat. Choose **one** of these on board B (either is
optional; the laptop chime/toast/Telegram still work without it):

| Option | Wiring on board B | Notes |
|---|---|---|
| **Red LED** (simplest) | GPIO 6 → **330 Ω** → LED anode (long leg); LED cathode (flat side) → GND | Active HIGH, ~5 mA. Good first choice; no transistor needed. |
| **Active buzzer module** (3-pin) | `I/O`/`S` → GPIO 6; `VCC` → 3V3 or 5 V as marked; `GND` → GND | Module must be **active** (has its own driver) — a passive piezo disc just clicks. |
| **Bare 5 V active buzzer** | GPIO 6 → **1 kΩ** → NPN base; emitter → GND; collector → buzzer −; buzzer + → 5 V; 1N4148 across buzzer (cathode to +5 V) for magnetic types | **Never** drive a bare buzzer directly from a GPIO — the pin cannot supply the current. |

Status LED (separate from the fall alarm): **GPIO 7 → 330 Ω → LED anode → GND**.
The receiver sketch blinks it only while joining the AP, then leaves it off.

How it behaves in the monitor:

* Confirmed fall + **Audible alert** on + not acknowledged → GPIO 6 HIGH (steady
  LED / continuous buzzer tone). The host repeats the ON frame every 1 s.
* **Acknowledge**, alert clears, you close/change the source, or the monitor
  stops sending for 3 s → GPIO 6 LOW.
* **Send test alert** in the sidebar pulses GPIO 6 for ~2 s when Hardware mode
  has board B's CSI port open — the quickest wiring check.
* Board B's Serial Monitor status line ends `alarm=0` or `alarm=1`. In Option H
  board B's USB port and the Bluetooth radar port are different ports.

The GPIO 6 ALERT parser in `receiver.ino` / `receiver_merged.ino` **compiles
clean** (2026-12-25, arduino-cli 1.6.1, esp32 core 3.3.12) but has **not been
flashed or run on hardware** in this workspace; the host-side frame encoding
and serial writing are covered by the test suite.

### 2.4 Power rules

The official DFRobot wiring powers VIN from the ESP32's 5 V pin, and at ≤100 mA
that is fine for this build. For **Option H**, board C is powered from a
regulated **5 V / 1 A USB adapter** at the ceiling, and its 5 V pin feeds the
radar. Board B (ESP32-S3) is USB-powered by the laptop and draws roughly
200–250 mA average with short Wi-Fi peaks; a laptop USB port or powered hub
handles it.

* **Option H preferred:** radar VIN → board C `VIN / 5V`, board C on its own
  5 V / 1 A USB adapter. Keep the radar wires short at the ceiling.
* **If the radar resets or `# radar init failed` appears**: add the 100 µF
  capacitor across the radar's 5 V and GND. Check the adapter really supplies
  5 V under load and that GND is common. If it still resets, use a separate
  regulated 5 V supply for the radar **with a common ground** (below).
* **Option B fallback:** radar VIN → board B `5V`, one USB-C cable to the
  laptop. Same failure check applies.
* **External 5 V:** connect external +5 V → radar VIN, external GND → radar GND
  **and** board GND. Do **not** also connect radar VIN to the board's 5 V pin —
  two supplies tied together back-feed one of them.
* Never connect anything to the board's 5 V pin while an external supply feeds
  that same pin.

### 2.5 Assembly order (power off, nothing plugged in)

1. Solder the 6-pin header to the radar if it is loose.
2. Solder headers to the three ESP32 boards if needed (A and B are S3, C is
   classic ESP32).
3. **Option H:** connect the four radar wires to board C: 5V→VIN, GND→GND,
   TX→GPIO16, RX→GPIO17. (Option B fallback: board B GPIO4/5.)
4. Fit board B's optional LEDs/buzzer driver: status LED on GPIO 7, and the
   red alert LED or active-buzzer driver on GPIO 6 (section 2.3).
5. Photograph the wiring before powering up. You will need it when a wire pulls out.
6. Check with a multimeter: 5 V pin to GND is **not** a short; no wire between 5 V
   and 3V3; radar VIN goes to the 5 V pin, not 3V3.
7. Only then: plug board B into the laptop, board A into the power bank, plug
   the Bluetooth dongle into the laptop, and power board C from the 5 V adapter.

---

## 3. Install the toolchain (one time)

### 3.1 Arduino IDE (recommended first time)

1. Install **Arduino IDE 2.x**.
2. `File → Preferences → Additional boards manager URLs`, add:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
3. `Tools → Board → Boards Manager`, install **esp32 by Espressif Systems**
   (3.x — the firmware is verified against 3.3.12).
4. Install the radar library. It is **not** in the Library Manager index:
   download `https://github.com/DFRobot/DFRobot_HumanDetection/archive/refs/heads/master.zip`
   then `Sketch → Include Library → Add .ZIP Library…`.
5. Check `File → Examples → DFRobot_HumanDetection` now exists. If it does not,
   the zip install failed.

### 3.2 arduino-cli (what the project uses)

```powershell
# one-time
arduino-cli core install esp32:esp32

Invoke-WebRequest -Uri https://github.com/DFRobot/DFRobot_HumanDetection/archive/refs/heads/master.zip -OutFile dfrobot.zip
arduino-cli config set library.enable_unsafe_install true
arduino-cli lib install --zip-path dfrobot.zip

# compile every sketch and run the software suite
python tools/verify.py --firmware
```

If the linker reports `file format not recognized`, a previous compile was
interrupted — run `python tools/verify.py --clean --firmware`.

---

## 4. Flash the boards

### 4.1 Board settings — boards A and B (ESP32-S3)

`Tools` menu, with **ESP32S3 Dev Module** selected:

| Setting | Value | Why |
|---|---|---|
| Board | ESP32S3 Dev Module | |
| Port | COMx for the board you are flashing | Plug in one board at a time. |
| **USB CDC On Boot** | **Enabled** | Without this, `Serial` goes to the UART pins and the USB port stays silent. This is the "dead board". |
| USB Mode | Hardware CDC and JTAG | Native USB serial. |
| Flash Size | 16MB (128Mb) | N16R8. |
| PSRAM | OPI PSRAM | N16R8. |
| Partition Scheme | 16M Flash (3MB APP/9.9MB FATFS) | Plenty for this firmware. |
| Upload Speed | 921600 | |

The verified `arduino-cli` equivalent is:

```
esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M
```

### 4.2 Board A — transmitter

1. Plug board A into the laptop **only for flashing** (it normally runs from a
   power bank).
2. Open `firmware/transmitter/transmitter.ino`.
3. Verify (✓), then Upload (→).
4. Open Serial Monitor at **115200**. You should see:

```
ShadowSense TX
AP      : ShadowSense-AP (ch 6)
IP      : 192.168.4.1
Target  : 192.168.4.255:5555 every 10 ms
sent=... stations=0
```

5. Unplug from the laptop, label the board **A**, and power it from the bank.
   A phone can see the `ShadowSense-AP` network as a sanity check.

### 4.3 Board C — ceiling radar, classic ESP32 (Option H)

1. Wire the radar to board C (section 2.1), power off.
2. Connect board C to the laptop by USB **for flashing**.
3. Select **Tools → Board → ESP32 Dev Module** (FQBN `esp32:esp32:esp32`); leave
   the other settings at their defaults. Open
   `firmware/radar_bridge_bt/radar_bridge_bt.ino`.
4. Set `INSTALL_HEIGHT_CM` to your **measured** ceiling height, then Verify (✓)
   and Upload (→). It must equal the height recorded in the test log.
5. Open Serial Monitor at **115200**. Expected:

```
# Bluetooth SPP 'ShadowSense-Radar' ready (pair PIN 1234)
# radar ready height=270cm
# bt=ready client=0 name=ShadowSense-Radar radar=1 sent=0 seq=0
```

If the radar does not answer you get
`# radar init failed: check 5V, common GND and TX/RX (GPIO16/17)` and the sketch
retries every 5 s. A radar that answers but always returns zeros looks exactly
like an empty room.

6. Unplug board C from the laptop, label it **C**, and power it from the
   **5 V / 1 A USB adapter** at the ceiling (radar facing straight down on a
   non-metal bracket).
7. Pair the laptop's USB Bluetooth dongle:
   * Plug the dongle in; confirm Bluetooth appears in **Settings → Bluetooth &
     devices**.
   * **Add device → Bluetooth → `ShadowSense-Radar`**. Enter PIN **`1234`** if
     Windows asks.
   * Open **More Bluetooth options → COM Ports** and note the **Outgoing** port
     Windows created (for example `COM6`). The number is assigned by Windows and
     differs per laptop/dongle — always use the one shown.
8. While the monitor is open on that COM port, board C's USB Serial Monitor (or
   a 5 V serial check at the bench) shows `client=1` and `sent` climbing by about
   5 per second.

### 4.4 Board B — CSI receiver, CSI only (Option H)

1. Do **not** wire the radar to board B and do **not** flash
   `receiver_merged.ino` for Option H. Open `firmware/receiver/receiver.ino`.
2. **Power board A first.** Board B joins A's AP at boot; if A is off, B waits
   20 s and then stops with `AP join failed`.
3. Plug board B into the laptop and Upload.
4. Open Serial Monitor at **921600** (native USB ignores the number, but match it
   to the host config). Expected:

```
csi ready channel=6
...
# csi=... rate=.../s dropped=... alarm=0
```

`alarm=0` should change to `alarm=1` while a confirmed, unacknowledged fall is
active (GPIO 6 HIGH), and back to `0` after you click **Acknowledge** or the
alert clears. If you wired the optional LED/buzzer, **Send test alert** pulses
it for ~2 s.

*Option B bench fallback:* wire the radar to board B (section 2.2), flash
`firmware/receiver_merged/receiver_merged.ino`, and expect the extra
`# radar ready height=270cm` line and `radar=1` in the `# csi=` status line
(which also ends `alarm=0` / `alarm=1`). If the radar does not answer there,
the sketch prints `# radar init failed: CSI-only from here` and CSI still
streams.

### 4.5 If upload never starts

* Hold **BOOT**, tap **RESET** (or **EN** on classic ESP32 board C), release
  **BOOT**, then Upload.
* On ESP32-S3, try the other USB-C port (the one labelled `UART`) — some clones
  only auto-reset on that one.
* On board C, install the USB-UART driver (CP210x or CH340) if Device Manager
  shows an unknown device.
* Replace the cable. Charge-only cables enumerate nothing.
* Close anything else holding the COM port (Serial Monitor, another dashboard).

---

## 5. Bring-up ladder

Run these in order. Each step isolates one layer, so a failure tells you where
the problem is. Do not skip to the dashboard.

| # | Step | What to do | Pass looks like |
|---|---|---|---|
| 0 | Toolchain | `python tools/verify.py --firmware` | software PASS, firmware PASS |
| 1 | Radar alone (board C) | Flash `radar_bridge_bt` to board C with the radar wired to GPIO16/17. Open Serial Monitor 115200. | `# radar ready height=270cm`, `# bt=ready ... radar=1`; after pairing `client=1` and `sent` climbs ~5/s |
| 2 | Radar frames | `dashboard/monitor.py` → Hardware, **Radar port** = the Bluetooth outgoing COM port (CSI port = board B once flashed, or none) | Radar panel shows Presence, Fall state, motion; no source errors |
| 3 | CSI link | Flash `receiver` to board B (CSI only) and `transmitter` to board A; power A first | `csi ready channel=6`, `rate` near 100/s |
| 4 | CSI reacts | Wave a hand across the line between the boards | Movement chart and subcarrier profile move; Windows analysed climbs every ~2 s |
| 5 | Room quiet | Stand still 30 s | Movement settles near baseline, no alerts, state Normal |
| 6 | Look-alikes | Sit, bend, lie on the mat | At most "Check on this"; **never** "Fall confirmed" |
| 7 | Controlled fall | On the mat, two people present | One confirmation, chime + toast + Telegram + board B red LED/buzzer on until Acknowledge, latency recorded |
| 8 | Recovery | Stand up and walk | Alert clears; LED/buzzer off; no repeat alert for the same event |

A radar that answers but always returns zeros looks exactly like an empty room.
If presence never changes in step 1, fix the radar before touching CSI.

*Option B bench fallback:* step 1 uses `radar_bridge.ino` on board B, step 2
watches the same USB port with Radar port = none, and step 3 flashes
`receiver_merged` to board B (`rate` near 100/s, `radar=1`).

---

## 6. Run the live dashboard

Board A on the power bank; board B on the laptop by USB; board C at the ceiling
on the 5 V adapter, paired to the laptop's USB Bluetooth dongle. Two ports matter:
board B's USB COM port and the **Outgoing** Bluetooth COM port (e.g. `COM6`).

```powershell
cd "C:\Users\prave\Downloads\New folder (4)\ShadowSense"

# find the ports (optional)
.\.venv\Scripts\python.exe -m serial.tools.list_ports -v

# live view (separate port from the simulation dashboard)
.\.venv\Scripts\python.exe -m streamlit run dashboard\monitor.py --server.port 8767
```

In the sidebar:

1. **Input:** Hardware.
2. **CSI port:** board B's USB COM port (`receiver.ino`, CSI only).
3. **Radar port:** the **Outgoing Bluetooth COM port** Windows created for
   `ShadowSense-Radar` (e.g. `COM6`). Opening it makes board C report
   `client=1`. (Option B fallback: `none`, radar shares board B's cable.
   Option C over Wi-Fi: `Wi-Fi radar (UDP 5556)`.)
4. **Session label:** e.g. `P1-D1-R1` **before** starting. This sends logs to
   `dataset/sessions/P1-D1-R1/` instead of the shared `dataset/` folder.
5. **Write CSV:** on.
6. Start. Expected: Packets climbing near 100/s, radar panel populated, no red
   source errors.

With Hardware mode running and board B selected as the CSI port, click **Send
test alert** once to check the laptop chime/toast/Telegram **and** the optional
red LED or buzzer on board B (GPIO 6 pulses HIGH for ~2 s). During a real
confirmed alert, GPIO 6 stays HIGH until you click **Acknowledge**; if the USB
cable is pulled or the monitor closes, board B turns it off after 3 s.

If the monitor shows no serial ports: plug in board B, plug in the Bluetooth
dongle, pair `ShadowSense-Radar`, then reload the page. Bluetooth COM ports
appear in the same list as USB ports once Windows has paired the device.

Use `dashboard/app.py` for the synthetic demo only. It never sends remote alerts
and its rows are marked simulated.

---

## 7. Placement

### Wi-Fi CSI

* Boards **2–3 m apart**, both at **1.2–1.5 m** height, clear line of sight.
* The person walks **across the line between the boards**, not behind one of
  them; the sensing zone is the Fresnel ellipsoid around that line.
* Keep both boards still during a session. Moving a board changes the channel and
  invalidates the run.
* Non-metal mounting. Stay on channel 6; changing channel mid-session discards
  the data.
* Board A on a power bank removes the laptop from the link and one USB port from
  the host.

### Bluetooth link (Option H)

* Keep the laptop/dongle within roughly **10 m** of the ceiling node in open
  air; ceilings, floors and walls reduce that. Check `client=1` and a rising
  `sent` count on board C's Serial Monitor before a session.
* Bluetooth Classic shares 2.4 GHz with Wi-Fi, but 16 bytes at 5 Hz beside a
  100 Hz CSI flood is negligible. If CSI rate drops sharply when the Bluetooth
  link connects, move the dongle a few centimetres away from board B or use a
  USB extension cable.
* Pairing is per laptop/dongle. If you change dongles or reinstall Windows,
  pair `ShadowSense-Radar` again and update the **Radar port** selection.

### 60 GHz radar

* **Overhead, facing straight down.** Fall mode assumes this. DFRobot's functional
  test used **2.7 m** and reported about a **4 m detection diameter**, not the
  11 m headline (that is motion detection).
* Set `INSTALL_HEIGHT_CM` to the measured height; a mismatch mis-calibrates fall
  decisions.
* Keep the cone clear: no fan, curtain, swinging cable, or shelf edge. Moving
  cloth is the classic false trigger.
* Non-metal bracket. Do not tape the radar to a steel beam or duct.
* Mark the floor zone so every participant lies in the same place.

---

## 8. Record a session

Follow `docs/test-protocol.md`. The short version:

1. `python tools/verify.py` passes.
2. Session label typed into the dashboard before Start.
3. Run the 12-minute script (empty, sitting, walking, three look-alikes,
   controlled fall, recovery).
4. Write start/end times for every event on paper, to the second.
5. After the run, rename `events.csv` per configuration before starting the next
   one (`hybrid.csv`, `csi_only.csv`, `radar_only.csv`).
6. Score with `software.evaluate` — never by reading the dashboard.

Minimum for any claim: two sessions on two different days.

---

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| No COM port appears | Charge-only cable, missing driver, wrong USB-C port | Data cable; use the `USB` port; check Device Manager for "USB Serial Device" |
| Upload stuck at `Connecting...` | Auto-reset not supported | Hold BOOT, tap RESET, release BOOT, upload |
| `AP join failed` | Board A off, out of range, or channel changed | Power A first; keep boards within a few metres; channel 6 in both sketches |
| `# radar init failed` | No 5 V, no common GND, TX/RX swapped, radar not booted | Board C (Option H): check 5 V at the module, common ground, cross TX→GPIO16 and RX→GPIO17. Board B (Option B): TX→GPIO4, RX→GPIO5. Wait 300 ms+ after power |
| Radar ready but presence always 0 | Wrong baud, wrong mode, nobody in cone, height wrong | 115200 8N1; `configWorkMode(eFallingMode)` is in the sketch; test under the mount |
| Radar resets or resets when Wi-Fi transmits | Supply sag / USB port current limit | 100 µF across radar 5 V/GND; for board C use a real 5 V / 1 A adapter; for Option B use a powered hub or external 5 V with common GND |
| Bluetooth settings missing / no dongle detected | Dongle not plugged in, BLE-only dongle, or driver missing | Plug a Classic-capable USB Bluetooth dongle; check Device Manager; a Bluetooth icon must appear in Settings → Bluetooth & devices |
| `ShadowSense-Radar` not found when pairing | Board C off, wrong sketch, or board C is an ESP32-S3 | Power board C from the 5 V adapter; Serial Monitor at 115200 must show `# Bluetooth SPP 'ShadowSense-Radar' ready`; board C must be classic ESP32 (S3 is BLE only) |
| Paired but no outgoing COM port | Pairing incomplete, or only an Incoming port exists | Finish pairing with PIN `1234`; More Bluetooth options → COM Ports → use the **Outgoing** port; reload the monitor |
| Radar port open but `client=0` / no radar frames | Wrong COM port, another program holding the port, or board C not paired | Pick the Outgoing COM port; close Serial Monitor on that port; power-cycle board C and reopen Radar port |
| Bluetooth link drops through the ceiling | Range / 2.4 GHz obstruction | Move the dongle closer or onto a USB extension; keep the ceiling node clear of metal; fall back to Option C (Wi-Fi) or Option B (USB) |
| Packets climb but Windows stays 0 | Timestamps, port contention, or wrong baud | Close other serial programs; confirm 921600; check `# csi=` rate line |
| Garbage or CRC errors | Another program on the port, or wrong baud | One reader only; native USB ignores baud but host config must still be 921600; on a Bluetooth port close any other SPP program |
| Toasts silent | Focus Assist / notifications off | Windows Settings → Notifications; already verified on this laptop |
| Telegram `403 bot can't send messages to the bot` | Chat ID is the bot's ID, not yours | Use the numeric user chat ID; see `docs/telegram-setup.md` |
| Fall never confirms | CSI-only or radar-only data; look-alike only | Confirmation requires **both** sensors plus stillness; check the Radar panel and the Decision log |
| Board B red LED / buzzer never turns on | Wrong pin or LED polarity, board B not the CSI port, **Audible alert** off, simulated mode, or old `receiver.ino` without alert support | Reflash `firmware/receiver/receiver.ino` (or `receiver_merged.ino` for Option B/C). LED: GPIO 6 → 330 Ω → anode (long leg), cathode → GND. In the monitor choose Hardware, CSI port = board B, Audible alert on, then click **Send test alert** — expect a ~2 s pulse and `alarm=1` in board B's status line |
| Board B LED / buzzer stays on | Alert is still confirmed and unacknowledged (by design), or board not receiving OFF | Click **Acknowledge**; stand up/walk so the alert clears; closing the monitor or unplugging USB turns GPIO 6 off automatically after 3 s |
| Buzzer silent or weak, or board B resets when it sounds | Bare buzzer driven directly from GPIO (too much current) or passive piezo disc | Use a 3-pin **active** buzzer module or NPN transistor driver (section 2.3); never 5 V on GPIO 6; use a data-grade USB cable or powered hub if board B browns out |
| Board B status never shows `alarm=1` during a confirmed alert | Monitor is a read-only remote viewer, Audible alert is off, or board B is not the CSI port | Drive it from the laptop `localhost` operator page with Audible alert on and CSI port set to board B |

---

## 10. Never do this

* 5 V into any GPIO, or radar VIN into 3V3.
* Drive a bare buzzer or any 5 V load directly from a GPIO — use the 330 Ω red
  LED, a 3-pin active buzzer module, or an NPN transistor driver on GPIO 6.
* Power the radar from 3V3 "just to test".
* Two 5 V sources tied together (board 5 V pin + external supply).
* Flash `radar_bridge_bt.ino` to an ESP32-S3 — it has BLE only, no Bluetooth Classic SPP. Board C must be a classic ESP32.
* Flash radar code to board B in Option H (use plain `receiver.ino` there), or `receiver_merged.ino` on board B while the radar is on the ceiling (it would wait 8 s and then relay UDP, not Bluetooth).
* Flash several boards at once or guess the COM port — plug in one board at a time.
* Use a 24 GHz presence sensor and call it radar fall detection.
* Test a fall alone or on a hard floor.
* Move the boards or change Wi-Fi channel mid-session and keep the data.
* Put simulated rows in a hardware results table.

---

## 11. Acceptance checklist (Option H)

- [ ] Radar header soldered; on board C check 5 V→VIN, GND→GND, TX→GPIO16, RX→GPIO17 continuity (Option B: board B GPIO4/5)
- [ ] `tools/verify.py --firmware` → software PASS, firmware PASS
- [ ] Board A: `transmitter.ino` flashed, AP `ShadowSense-AP` visible, runs from bank
- [ ] Board B: `receiver.ino` flashed (CSI only), `csi ready channel=6`, rate near 100/s, status shows `alarm=0`
- [ ] Board B optional red LED (GPIO 6 → 330 Ω → LED → GND) or active buzzer driver wired; **Send test alert** pulses it ~2 s; `alarm=1` and output on during a confirmed alert, off on Acknowledge
- [ ] Board C: `radar_bridge_bt.ino` flashed, `bt=ready … radar=1`, on the 5 V / 1 A adapter
- [ ] USB Bluetooth dongle detected; `ShadowSense-Radar` paired with PIN `1234`; outgoing COM port noted
- [ ] Monitor Hardware: CSI port = board B, Radar port = outgoing Bluetooth COM; board C shows `client=1`, `sent` climbing ~5/s
- [ ] Packets ≈100/s in Hardware mode, radar panel populated, no source errors
- [ ] Hand wave moves the CSI charts
- [ ] Radar presence follows a person under the mount
- [ ] 30 s still → Normal, no alert
- [ ] Sitting / bending / lying → at most "Check on this"
- [ ] Controlled fall → exactly one confirmation, chime + toast + Telegram + board B red LED/buzzer
- [ ] Acknowledge hides the alert; a new event alerts again
- [ ] `INSTALL_HEIGHT_CM` on board C matches the measured mount height
- [ ] Session logs land in `dataset/sessions/<label>/`
