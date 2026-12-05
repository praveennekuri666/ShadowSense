# Hardware build guide — from boxes to first alert

This is the complete physical build: what to buy, how to wire it, how to flash the
two boards, and the order to test in so a failure points at one layer instead of
"it doesn't work".

Read `wiring.md` for the design rationale and `BOM.md` for the budget. This file
is the build procedure.

**There is no code to install on the radar.** The C1001 is a UART sensor with its
own firmware. Only the two ESP32-S3 boards are flashed.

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
| 6 | 5 mm LED + 330 Ω resistor (optional) | 1 each | ₹10 | GPIO 7 "joining the AP" indicator. The sketch blinks it. |
| 7 | 100 µF electrolytic capacitor (optional) | 1 | ₹10 | Across the radar's 5 V/GND only if it resets when Wi-Fi transmits. |
| 8 | Radar mount for a 2.7 m ceiling, non-metal | 1 | ₹150–400 | Bracket/boom arm + tape. Radar must face straight down, cone unobstructed. |
| 9 | Fall mat | 1 | ₹0–800 | Safety, not electronics. A mattress or thick mat works. |

**Expected total:** ₹5,400–6,200 including shipping — inside the ₹7,000 cap.

### Do not buy

* **LD2410 / 24 GHz presence sensor** — detects presence, not falls.
* **USB-TTL adapter** — not needed for the recommended single-cable build.
* **ESP32-CAM or any camera** — the project is camera-free by design.
* **Buzzer / relay** — on-board alarm was deliberately skipped; alerts are on the
  laptop (chime, toast, Telegram).
* **ESP32-S3 "Mini" or header-less clones** — pin names and PSRAM options differ,
  and the verified FQBN will not match.

### Check on arrival

1. Radar box contains the module **and a loose 6-pin male header**. The header
   must be soldered to the module before wiring — if you cannot solder, ask the
   seller for a pre-soldered unit.
2. Both ESP32 boards have headers already soldered and a USB-C port labelled
   `USB` (native), not only `UART`.
3. Both USB-C cables transfer data, not just power.

---

## 2. The circuit

Two boards, one Wi-Fi link, one USB cable to the laptop.

```
        Board A (ESP32-S3)                        Board B (ESP32-S3)
        transmitter.ino                           receiver_merged.ino
        powered by power bank                      powered by laptop USB-C
              │                                          │
              │ 2.4 GHz Wi-Fi, AP "ShadowSense-AP", ch 6 │
              └──────────────  ~~~~~~~~~~~~~~~~  ────────┘
                                                         │ 5V  ─────────► C1001 VIN
                                                         │ GND ─────────► C1001 GND
                                                         │ GPIO4 (RX) ◄── C1001 TX
                                                         │ GPIO5 (TX) ──► C1001 RX
                                                         │ GPIO7 ─[330Ω]─ LED ─ GND   (optional)
                                                         ▼
                                                    laptop USB
                                              (CSI + radar frames, 921600)
```

Only board B is wired to anything. Board A is a battery-powered Wi-Fi beacon.

### 2.1 C1001 → board B

This matches DFRobot's own ESP32-S3 example and the firmware's pin constants.

| C1001 pin | Board B pin | Wire direction | Note |
|---|---|---|---|
| **VIN** | **5V** | board → radar | USB VBUS. **Never 3V3.** Radar draws ≤100 mA. |
| **GND** | **GND** | common | Mandatory. Without it the UART floats and reads zeros. |
| **TX** | **GPIO 4** | radar → board | 115200 8N1. This is UART1 RX in the sketch. |
| **RX** | **GPIO 5** | board → radar | Needed: the sketch sends `configWorkMode(eFallingMode)` and the mount height. |
| IO1 | — | — | 3.3 V fall-level output; unused. |
| IO2 | — | — | 3.3 V presence-level output; unused. |

TX and RX **cross**. Module TX goes to board RX (GPIO 4); module RX goes to board
TX (GPIO 5). This is the most common wiring mistake and it looks like a dead
radar.

The module's pins are labelled on the silkscreen. Read the labels rather than
counting from an end — pin order has varied between batches.

### 2.2 Optional status LED

| From | To |
|---|---|
| GPIO 7 | 330 Ω → LED anode |
| LED cathode | GND |

The receiver sketches blink this while joining the AP, then leave it off. It is
not a fall alarm. Do not drive a buzzer from a GPIO — the pins cannot supply the
current.

### 2.3 Power rules

The official DFRobot wiring powers VIN from the ESP32's 5 V pin, and at ≤100 mA
that is fine for this build. Total board B draw is roughly 200–250 mA average,
with short Wi-Fi peaks; a laptop USB port or powered hub handles it.

* **Preferred:** radar VIN → board B `5V`, one USB-C cable to the laptop.
  Simplest, and what the firmware expects.
* **If the radar resets when Wi-Fi transmits** (you will see `# radar init failed`
  or presence flicker): add the 100 µF capacitor across the radar's 5 V and GND,
  use a powered hub, or move the radar to an external regulated 5 V supply.
* **External 5 V:** connect external +5 V → radar VIN, external GND → radar GND
  **and** board GND. Do **not** also connect radar VIN to the board's 5 V pin —
  two supplies tied together back-feed one of them.
* Never connect anything to the board's 5 V pin while an external supply feeds
  that same pin.

### 2.4 Assembly order (power off, nothing plugged in)

1. Solder the 6-pin header to the radar if it is loose.
2. Solder headers to the ESP32 boards if needed.
3. Connect the four radar wires: 5V, GND, TX→GPIO4, RX→GPIO5.
4. Fit the LED and resistor if used.
5. Photograph the wiring before powering up. You will need it when a wire pulls out.
6. Check with a multimeter: 5 V pin to GND is **not** a short; no wire between 5 V
   and 3V3; radar VIN goes to the 5 V pin, not 3V3.
7. Only then plug board B into the laptop and board A into the power bank.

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

### 4.1 Board settings (both boards)

`Tools` menu, with **ESP32S3 Dev Module** selected:

| Setting | Value | Why |
|---|---|---|
| Board | ESP32S3 Dev Module | |
| Port | COMx for the board you are flashing | Only one board is plugged into the laptop at a time. |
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

### 4.3 Board B — receiver + radar

1. Wire the radar to board B (section 2.1).
2. Open `firmware/receiver_merged/receiver_merged.ino`.
3. **Power board A first.** Board B joins A's AP at boot; if A is off, B waits
   20 s and then stops with `AP join failed`.
4. Plug board B into the laptop and Upload.
5. Open Serial Monitor at **921600** (native USB ignores the number, but match it
   to the host config). Expected:

```
csi ready channel=6
# radar ready height=270cm
...
# csi=... rate=.../s dropped=... radar=1
```

If the radar is not wired or does not answer, you get
`# radar init failed: CSI-only from here` and CSI still streams. That is a
deliberate degradation, not a crash.

6. Set `INSTALL_HEIGHT_CM` to your **measured** ceiling height before the real
   sessions, then reflash. It must equal the height recorded in the test log.

### 4.4 If upload never starts

* Hold **BOOT**, tap **RESET**, release **BOOT**, then Upload.
* Try the other USB-C port (the one labelled `UART`) — some clones only
  auto-reset on that one.
* Replace the cable. Charge-only cables enumerate nothing.
* Close anything else holding the COM port (Serial Monitor, another dashboard).

---

## 5. Bring-up ladder

Run these in order. Each step isolates one layer, so a failure tells you where
the problem is. Do not skip to the dashboard.

| # | Step | What to do | Pass looks like |
|---|---|---|---|
| 0 | Toolchain | `python tools/verify.py --firmware` | software PASS, firmware PASS |
| 1 | Radar alone | Flash `firmware/radar_bridge/radar_bridge.ino` to board B with the radar wired. Open Serial Monitor 921600. | `# radar bridge ready height=270cm`; walking under the radar changes presence |
| 2 | Radar frames | Watch the same port in `dashboard/monitor.py` (Hardware, CSI port = B, radar port = B or none) | Radar panel shows Presence, Fall state, motion; no source errors |
| 3 | CSI link | Flash `receiver_merged` to B, `transmitter` to A, A powered first | `csi ready channel=6`, `rate` near 100/s, `radar=1` |
| 4 | CSI reacts | Wave a hand across the line between the boards | Movement chart and subcarrier profile move; Windows analysed climbs every ~2 s |
| 5 | Room quiet | Stand still 30 s | Movement settles near baseline, no alerts, state Normal |
| 6 | Look-alikes | Sit, bend, lie on the mat | At most "Check on this"; **never** "Fall confirmed" |
| 7 | Controlled fall | On the mat, two people present | One confirmation, chime + toast + Telegram, latency recorded |
| 8 | Recovery | Stand up and walk | Alert clears; no repeat alert for the same event |

A radar that answers but always returns zeros looks exactly like an empty room.
If presence never changes in step 1, fix the radar before touching CSI.

---

## 6. Run the live dashboard

Board A on the power bank, board B on the laptop. Only one COM port should exist.

```powershell
cd "C:\Users\prave\Downloads\New folder (4)\ShadowSense"

# find the port (optional)
.\.venv\Scripts\python.exe -m serial.tools.list_ports -v

# live view (separate port from the simulation dashboard)
.\.venv\Scripts\python.exe -m streamlit run dashboard\monitor.py --server.port 8767
```

In the sidebar:

1. **Input:** Hardware.
2. **CSI port:** the ESP32's COM port.
3. **Radar port:** `none` — the merged sketch sends radar frames on the same
   cable, and the host routes them by frame type.
4. **Session label:** e.g. `P1-D1-R1` **before** starting. This sends logs to
   `dataset/sessions/P1-D1-R1/` instead of the shared `dataset/` folder.
5. **Write CSV:** on.
6. Start. Expected: Packets climbing near 100/s, radar panel populated, no red
   source errors.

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
| `# radar init failed` | No 5 V, no common GND, TX/RX swapped, radar not booted | Check 5 V at the module, common ground, cross TX→GPIO4 and RX→GPIO5; wait 300 ms+ after power |
| Radar ready but presence always 0 | Wrong baud, wrong mode, nobody in cone, height wrong | 115200 8N1; `configWorkMode(eFallingMode)` is in the sketch; test under the mount |
| Radar resets when Wi-Fi transmits | USB port current limit / supply sag | 100 µF across radar 5 V/GND; powered hub; external 5 V with common GND |
| Packets climb but Windows stays 0 | Timestamps, port contention, or wrong baud | Close other serial programs; confirm 921600; check `# csi=` rate line |
| Garbage or CRC errors | Another program on the port, or wrong baud | One reader only; native USB ignores baud but host config must still be 921600 |
| Toasts silent | Focus Assist / notifications off | Windows Settings → Notifications; already verified on this laptop |
| Telegram `403 bot can't send messages to the bot` | Chat ID is the bot's ID, not yours | Use the numeric user chat ID; see `docs/telegram-setup.md` |
| Fall never confirms | CSI-only or radar-only data; look-alike only | Confirmation requires **both** sensors plus stillness; check the Radar panel and the Decision log |

---

## 10. Never do this

* 5 V into any GPIO, or radar VIN into 3V3.
* Power the radar from 3V3 "just to test".
* Two 5 V sources tied together (board 5 V pin + external supply).
* Flash both boards at once or guess the COM port — unplug the other board.
* Use a 24 GHz presence sensor and call it radar fall detection.
* Test a fall alone or on a hard floor.
* Move the boards or change Wi-Fi channel mid-session and keep the data.
* Put simulated rows in a hardware results table.

---

## 11. Acceptance checklist

- [ ] Radar header soldered; 5 V, GND, TX→GPIO4, RX→GPIO5 continuity checked
- [ ] `tools/verify.py --firmware` → software PASS, firmware PASS
- [ ] Board A: transmitter flashed, AP `ShadowSense-AP` visible, runs from bank
- [ ] Board B: receiver_merged flashed, `csi ready channel=6`, `radar=1`
- [ ] Packets ≈100/s in Hardware mode, no source errors
- [ ] Hand wave moves the CSI charts
- [ ] Radar presence follows a person under the mount
- [ ] 30 s still → Normal, no alert
- [ ] Sitting / bending / lying → at most "Check on this"
- [ ] Controlled fall → exactly one confirmation, chime + toast + Telegram
- [ ] Acknowledge hides the alert; a new event alerts again
- [ ] `INSTALL_HEIGHT_CM` matches the measured mount height
- [ ] Session logs land in `dataset/sessions/<label>/`
