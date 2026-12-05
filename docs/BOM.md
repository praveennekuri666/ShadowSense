# Bill of materials

Prices are the ones quoted in the planning discussion, not live checkout totals.
Confirm each at checkout before ordering — the C1001 moves between distributors
and Indian stock is thin.

## Hybrid build

| # | Item | Qty | Unit | Total | Notes |
|---|---|---|---|---|---|
| 1 | DFRobot C1001 60 GHz mmWave human detection (SEN0623) | 1 | ₹3,779 | ₹3,779 | The only sensor that reports fall state directly. Buy first. |
| 2 | ESP32-S3 DevKit, N16R8, pre-soldered headers | 2 | ₹777 | ₹1,554 | Board A transmits, board B receives CSI. Identical boards. |
| 3 | USB-TTL adapter (CH340) | 1 | ₹120 | ₹120 | **Not needed** with the merged sketch (`receiver_merged.ino`): the radar shares the receiver board's USB cable. Buy only if you use the 3-board option. |
| 4 | Breadboard + jumper wires | 1 | ₹200 | ₹200 | Half-size is enough. |
| 5 | LEDs, resistors (buzzer optional) | 1 | ₹100 | ₹100 | Status LED only; the shipped build alerts on the laptop (chime/toast/Telegram), so the 5 V buzzer is optional. |
| 6 | USB cables + 5 V supply | 1 | ₹200 | ₹200 | Two data cables, one 5 V/1 A supply for the radar. |
| 7 | Mounting (tape, bracket, tripod) | 1 | ₹150 | ₹150 | Radar needs overhead mounting — see wiring.md. |
| | **Subtotal** | | | **₹6,103** | |
| 8 | Shipping + GST estimate | | | ₹600 | ~10%. Element14/Mouser add GST at checkout. |
| | **Expected total** | | | **₹6,703** | |

That leaves roughly **₹300** against the ₹7,000 cap. That is not a contingency;
it is change. If any line rises by more than 5%, the BOM must change, not the
budget.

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

## Reduced scopes

| Scope | Items | Cost | What you get |
|---|---|---|---|
| Radar only | 1, 2 (×1), 4, 5, 6, 7 | ≈ ₹4,600 | A working fall detector in ~2 weeks. No research contribution, but a finished demo. |
| CSI only | 2 (×2), 4, 5, 6 | ≈ ₹2,100 | Real signal-processing work and a research question. No ready-made fall output — everything must be learned. |
| Hybrid | all | ≈ ₹6,700 | What the plan specifies. Highest ceiling, highest risk. |

## Order of purchase

1. C1001 + one ESP32-S3. Prove the radar reads and the firmware toolchain works.
2. Second ESP32-S3 only after CSI frames arrive on the laptop.
3. Radar mounting last — it depends on where the test room allows a ceiling
   mount.
