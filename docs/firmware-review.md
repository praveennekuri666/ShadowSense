# Firmware review — CSI capture path

Scope: `firmware/transmitter`, `firmware/receiver`, `firmware/receiver_merged`,
`firmware/radar_bridge`, read against Espressif's `esp-csi` reference and the
ESP-IDF 5.x CSI API (Arduino ESP32 core 3.3.12).

Status: **findings only, not yet applied.** All six sketches compile clean with
`arduino-cli` 1.6.1 / ESP32 core 3.3.12 (2026-12-25):
`firmware/transmitter`, `firmware/receiver`, `firmware/receiver_merged` and
`firmware/radar_bridge` (ESP32-S3), plus `firmware/radar_bridge_wifi` (classic
ESP32 ceiling radar node, Wi-Fi UDP 5556) and `firmware/radar_bridge_bt`
(classic ESP32, Bluetooth Classic SPP; its `SerialBT.setPin` call needed the
two-argument, after-`begin()` form). The UDP 5556 relay in
`firmware/receiver_merged` and the host→board `ALERT` frame parser / GPIO 6 red
LED / active buzzer output in `firmware/receiver` and
`firmware/receiver_merged` (3 s heartbeat timeout, active only while the host
monitor sends ON frames) are included in that compile. Nothing here has run on
hardware, and none of the fixes below have been compiled yet.
`tools/verify.py --firmware` builds both classic-ESP32 ceiling sketches with
FQBN `esp32:esp32:esp32`, so six sketches in total.

Severity is about data quality, not crashes. A CSI bug that silently changes
the subcarrier count is worse than one that panics, because the model trains on
it and nobody notices.

---

## F1 — Bandwidth is not pinned, but `config.py` assumes HT20 (high)

`config.py` says:

```python
CSI_SUBCARRIERS = 64  # ESP32 HT20 CSI: 128 bytes -> 64 (imag, real) pairs
```

The firmware enables `lltf_en`, `htltf_en` and `stbc_htltf2_en`, and sizes the
buffer for 256 bytes ("HT40 worst case"). Neither sketch calls
`esp_wifi_set_bandwidth`, so the radio uses its default. For a softAP in the
2.4 GHz band the ESP-IDF default is **HT40**, which gives 256-byte CSI
(128 subcarriers) when the AP sends a 40 MHz PPDU.

Consequences:

* The Wokwi bench and `Simulator` produce 64 subcarriers; real hardware may
  produce 128. Feature values (`subcarrier_spread`, `entropy`) are not
  comparable between the two.
* If the AP and STA ever negotiate differently between sessions, the subcarrier
  count changes between recordings. `pipeline.py` truncates to the shortest
  frame in the window, so it will not crash — it will quietly train on a
  different signal than the one it was tuned on.

Fix: pin both ends to HT20, which is what `esp-csi` does and what `config.py`
already assumes.

Transmitter, after `WiFi.softAP(...)`:

```cpp
esp_wifi_set_bandwidth(WIFI_IF_AP, WIFI_BW_HT20);
```

Receiver and merged receiver, after the AP join succeeds:

```cpp
esp_wifi_set_bandwidth(WIFI_IF_STA, WIFI_BW_HT20);
```

`#include "esp_wifi.h"` is already present in the receiver sketches; the
transmitter needs it added.

Acceptance: `# csi=...` rate line plus a host-side check that every CSI frame
reports `nsubs == 64`.

---

## F2 — `first_word_invalid` is ignored (medium)

Both receivers copy `info->buf` straight into the queue:

```cpp
memcpy(ev.data, info->buf, ev.len);
```

ESP-IDF sets `info->first_word_invalid` when the first four bytes of the buffer
(the first subcarrier's imag/real pair) are corrupted, which happens on antenna
diversity switches. Espressif's own examples check this flag.

Effect if ignored: subcarrier 0 occasionally carries a random spike. That shows
up as a false motion peak in exactly the feature the detector relies on, and it
is invisible in the logs.

Fix (keeps frame length stable, so no protocol change):

```cpp
if (info->len >= 4 && info->first_word_invalid) {
  memset(ev.data, 0, 4);
  firstWordBad++;
}
```

Add `static volatile uint32_t firstWordBad = 0;` and print it in the 5 s status
line so the rate is visible.

---

## F3 — CSI drop count never reaches the host (medium)

The queue drops frames when it is full and increments `dropped`, but the only
place that number is printed is the plain-ASCII `# csi=...` line, which the
host's `FrameDecoder` discards (no `AA 55` sync word).

So `evaluate.py` can score a session that silently lost 30% of its frames and
report good numbers. That is a data-quality hole in a project whose whole point
is honest metrics.

`software/protocol.py` already defines `TYPE_STATUS = 0x03` and the docstring
shows `b"csi ready nsubs=64"` as its payload. Use it:

```cpp
static void sendStatus(const char *text) {
  emitFrame(MSG_STATUS, (uint8_t *)text, (uint16_t)strlen(text));
}
```

with `static const uint8_t MSG_STATUS = 0x03;`, then emit
`"csi=<n> dropped=<n> firstword=<n>"` every 5 s. The host can log it next to
the session so a lossy recording is visible after the fact.

This is a protocol addition, so it needs a host-side reader in
`software/sources.py` before it is useful; until then the ASCII line is still
the fallback.

---

## F4 — Unchecked return values on CSI setup (low)

`esp_wifi_set_csi_config`, `esp_wifi_set_csi_rx_cb` and `esp_wifi_set_csi` all
return `esp_err_t`. They are called without checking. If any fails, the sketch
prints `csi ready` anyway and the operator spends the next hour debugging the
host.

Fix: check each, print the error code, and do not print `csi ready` unless all
three returned `ESP_OK`.

---

## F5 — `IRAM_ATTR` on `onCsi` is unnecessary (cosmetic)

The CSI callback runs in the Wi-Fi task, not an ISR, so it is not required to
live in IRAM, and it calls flash-resident code (`memcpy`, `xQueueSend`). It is
harmless today. Remove it to avoid implying ISR constraints that do not exist.

---

## Checked and deliberately not changed

* **Radar timestamp uses `millis()`, CSI uses `esp_timer_get_time()`.** On
  ESP32 both count from boot off the same timer, so they are the same epoch to
  within a millisecond. No change.
* **`SERIAL_BAUD = 921600` over native USB CDC.** The baud rate is ignored by
  USB CDC; it matters only if a UART bridge is used. Harmless, keep it.
* **Promiscuous filter = DATA only.** Correct: management frames would add
  beacon-rate CSI that the detector was not designed around.
* **`Serial.println` before the first binary frame.** The host skips bytes
  until `AA 55`; this is already handled and tested.
* **Queue depth 96 x 264 bytes (~25 KB).** Reasonable for 100 Hz capture; the
  drop counter (F3) is what makes it observable.

---

## Order to apply

1. F1 (bandwidth) — changes the data, so do it before any recording.
2. F2 (first word) — same reason, and it is four lines.
3. F4 (error checks) — cheap, prevents a misleading "ready".
4. F3 (status frame) — needs a host-side change; do it before the first real
   session so lossy data is visible.
5. F5 — cosmetic, any time.

After each change: `python tools\verify.py --firmware` and, once hardware
exists, the bring-up ladder in `docs/hardware-build-guide.md`.
