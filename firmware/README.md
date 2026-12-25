# Firmware — one file per board (Option H)

The selected layout uses **three boards and three firmware files**:

| Board | Hardware | Flash this sketch | Notes |
|---|---|---|---|
| **A** | ESP32-S3 DevKit | [`transmitter/transmitter.ino`](transmitter/transmitter.ino) | SoftAP `ShadowSense-AP` + 100 Hz UDP flood. Power from a power bank. |
| **B** | ESP32-S3 DevKit | [`receiver/receiver.ino`](receiver/receiver.ino) | CSI receiver, USB to laptop. Optional red LED / active buzzer alert on GPIO 6. |
| **C** | Classic ESP32-WROOM-32 (not S3) | [`radar_bridge_bt/radar_bridge_bt.ino`](radar_bridge_bt/radar_bridge_bt.ino) | C1001 radar on UART2 (GPIO16 RX / GPIO17 TX), Bluetooth Classic SPP `ShadowSense-Radar`, PIN `1234`. |

Arduino IDE board settings:

* Boards A and B: **ESP32S3 Dev Module**, **USB CDC On Boot: Enabled**, PSRAM **OPI PSRAM**, Flash 16 MB.
* Board C: **ESP32 Dev Module** (classic ESP32), Serial Monitor 115200.

Command-line compile (all three):

```powershell
arduino-cli compile --fqbn "esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M" firmware/transmitter
arduino-cli compile --fqbn "esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M" firmware/receiver
arduino-cli compile --fqbn "esp32:esp32:esp32" firmware/radar_bridge_bt
```

All six sketches in this folder were compiled clean on 2026-12-25
(`arduino-cli` 1.6.1, `esp32:esp32` core 3.3.12, `DFRobot_HumanDetection` 1.0.0).
Nothing has been flashed or run on real hardware yet.

## Optional fallback sketches (not needed for Option H)

These are kept for the bench fallback / Wi-Fi alternative described in
`docs/wiring.md`; you do not flash them for the three-board Option H build.

| Sketch | Use |
|---|---|
| [`receiver_merged/receiver_merged.ino`](receiver_merged/receiver_merged.ino) | **Option B** bench fallback: CSI + radar on board B with one USB cable (radar on GPIO4/5); also relays UDP 5556 radar for **Option C**. |
| [`radar_bridge/radar_bridge.ino`](radar_bridge/radar_bridge.ino) | Radar-only USB bridge for an ESP32-S3 (radar on GPIO4/5), bench test. |
| [`radar_bridge_wifi/radar_bridge_wifi.ino`](radar_bridge_wifi/radar_bridge_wifi.ino) | **Option C** Wi-Fi alternative: classic ESP32 ceiling radar over UDP 5556 (copy `wifi_config.example.h` to `wifi_config.h`). |
