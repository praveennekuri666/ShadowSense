# Bill of materials

Prices are the ones quoted in the planning discussion, not live checkout totals.
Confirm each at checkout before ordering — the C1001 moves between distributors
and Indian stock is thin.

## Hybrid build

| # | Item | Qty | Unit | Total | Notes |
|---|---|---|---|---|---|
| 1 | DFRobot C1001 60 GHz mmWave human detection (SEN0623) | 1 | ₹3,779 | ₹3,779 | The only sensor that reports fall state directly. Buy first. |
| 2 | ESP32-S3 DevKit, N16R8, pre-soldered headers | 2 | ₹777 | ₹1,554 | Board A transmits, board B receives CSI. Identical boards. |
| 3 | USB-TTL adapter (CH340) | 1 | ₹120 | ₹120 | **Not needed** for Option H (radar on board C UART2), Option B (merged sketch, radar shares board B's USB cable) or Option C (ceiling node). Buy only if you use the 3-board bench option. |
| 4 | Breadboard + jumper wires | 1 | ₹200 | ₹200 | Half-size is enough. |
| 5 | LEDs, resistors (buzzer optional) | 1 | ₹100 | ₹100 | Board B: GPIO 7 status LED + **GPIO 6 red fall-alert LED** with 330 Ω resistors (active HIGH; host `ALERT` frame over USB). Optional alternative: 3-pin **active** buzzer module on GPIO 6, or bare 5 V active buzzer + NPN transistor (S8050/2N2222), 1 kΩ base resistor and 1N4148 diode, ≈₹30–80 extra. Never drive a bare buzzer from a GPIO. Laptop chime/toast/Telegram still work without it. |
| 6 | USB cables + 5 V supply | 1 | ₹200 | ₹200 | Two data cables, one 5 V/1 A supply for the radar. |
| 7 | Mounting (tape, bracket, tripod) | 1 | ₹150 | ₹150 | Radar needs overhead mounting — see wiring.md. |
| | **Subtotal** | | | **₹6,103** | |
| 8 | Shipping + GST estimate | | | ₹600 | ~10%. Element14/Mouser add GST at checkout. |
| | **Expected total** | | | **₹6,703** | |

That leaves roughly **₹300** against the ₹7,000 cap. That is not a contingency;
it is change. If any line rises by more than 5%, the BOM must change, not the
budget.

## Option H additions — selected ceiling Bluetooth layout

Option H keeps the hybrid build above (boards A and B stay ESP32-S3 CSI-only)
and adds a **classic ESP32 ceiling node** (board C) plus a **USB Bluetooth
dongle** on the laptop. Prices below are planning estimates, not live quotes —
confirm at checkout.

| # | Item | Qty | Unit (indicative) | Notes |
|---|---|---|---|---|
| H1 | Classic ESP32-WROOM-32 DevKit (Arduino board **ESP32 Dev Module**), pre-soldered headers | 1 | ₹400–650 | Board C at the ceiling. **Must be classic ESP32** — it has Bluetooth Classic SPP; the ESP32-S3 (boards A/B) has BLE only. |
| H2 | USB Bluetooth dongle (Bluetooth 4.0/5.x, supports Classic SPP / Windows COM ports) | 1 | ₹300–700 | Required: this laptop currently reports no built-in Bluetooth radio. |
| H3 | 5 V / 1 A USB adapter + USB cable for board C | 1 | ₹0 if owned, else ₹200–400 | Powers the ceiling node from the room's mains socket. |
| H4 | 100 µF electrolytic capacitor (optional) | 1 | ₹10 | Across the radar's 5 V/GND if the ceiling supply wires are long. |
| H5 | Female–female Dupont jumpers for board C | 4 | reuse item 4 | Same 6–10 pack as the rest of the build. |

**Option H addition: roughly ₹700–1,700.** The hybrid build is ₹5,400–6,200, so
Option H lands around **₹6,100–7,900** depending on dongle/board prices and
whether the 5 V adapter is already owned. That can exceed the ₹7,000 cap; either
revisit the cap or use Option B (radar on board B, no extra hardware) until the
dongle and board C arrive. Wiring and diagrams: `docs/option-bluetooth-circuit.png`
and `docs/option-bluetooth-3d.png`; steps in `docs/wiring.md` ("Option H").

## Price check (24 Nov 2026)

The planning figures above are conservative. Live listings found while writing
`docs/hardware-build-guide.md`:

| Item | Listing | Price |
|---|---|---|
| C1001 SEN0623 | FabToLab, in stock | ₹2,849 |
| C1001 SEN0623 | element14 India | ₹3,779 |
| ESP32-S3-DevKitC-1 N16R8 | compoindia | ₹885 + 18% GST ≈ ₹1,044 |

Buying the radar at ₹2,849 brings the build to roughly **₹5,400–6,200** including
shipping, so the ₹7,000 cap holds with margin. Prices move; confirm at checkout
rather than trusting this table.

## Where the money can go wrong

* **C1001 availability.** If it is out of stock, do **not** substitute a cheap
  24 GHz presence sensor (LD2410 and similar). They detect presence and
  micro-motion, not falls; the project would silently lose its radar half.
* **ESP32-S3 revisions.** Some cheap boards ship without USB-CDC support on the
  native port, or without headers. Both boards must be flashable over the same
  cable type.
* **Cables.** Charge-only USB cables are the single most common "dead board"
  cause. Order two data cables.
* **Buzzer driver.** A bare 5 V buzzer on GPIO 6 can draw more current than the
  ESP32-S3 pin supplies. A red LED + 330 Ω is the cheap safe choice; if you want
  sound, buy an **active** buzzer module or the NPN parts above.

## Reduced scopes

| Scope | Items | Cost | What you get |
|---|---|---|---|
| Radar only | 1, 2 (×1), 4, 5, 6, 7 | ≈ ₹4,600 | A working fall detector in ~2 weeks. No research contribution, but a finished demo. |
| CSI only | 2 (×2), 4, 5, 6 | ≈ ₹2,100 | Real signal-processing work and a research question. No ready-made fall output — everything must be learned. |
| Hybrid | all | ≈ ₹6,700 | What the plan specifies. Highest ceiling, highest risk. |

## Order of purchase

1. C1001 + one ESP32-S3. Prove the radar reads and the firmware toolchain works.
2. For Option H, add the classic ESP32 (board C), the USB Bluetooth dongle and
   the 5 V / 1 A adapter to the same order — without the dongle the laptop
   cannot pair with the ceiling node.
3. Second ESP32-S3 only after CSI frames arrive on the laptop.
4. Radar mounting last — it depends on where the test room allows a ceiling
   mount.
