/*
 * ShadowSense receiver — board B
 *
 * Joins the transmitter's AP, turns on promiscuous mode, and records the
 * channel state information (CSI) of every data frame it overhears. Each
 * snapshot is queued from the Wi-Fi task and written to USB as a ShadowSense
 * frame (see software/protocol.py).
 *
 * Target: ESP32-S3 DevKit, Arduino ESP32 core 3.x
 *   Tools -> Board: ESP32S3 Dev Module
 *   Tools -> USB CDC On Boot: Enabled      <-- required, or USB stays silent
 *
 * Alert output (board B): the host monitor sends a 1-byte ALERT frame
 * (type 0x04, see software/protocol.py) over this same USB port while a
 * confirmed fall is unacknowledged. GPIO 6 goes HIGH for a red LED
 * (GPIO6 -> 330 ohm -> LED anode, cathode -> GND) or an active buzzer driven
 * through an NPN transistor (never a bare buzzer straight from the pin). It
 * goes LOW on the host's OFF frame, on acknowledge/session close, or after
 * 3 s with no heartbeat ON frame (USB unplugged or monitor closed).
 *
 * Byte order note: ESP-IDF stores each subcarrier as (imag, real). The host
 * decodes it that way; do not reorder here.
 */

#include <WiFi.h>
#include "esp_wifi.h"
#include "esp_timer.h"

static const char *AP_SSID = "ShadowSense-AP";
static const char *AP_PASS = "shadowsense";
static const uint32_t SERIAL_BAUD = 921600;

static const uint8_t LED_PIN = 7;    // status LED: blinks while joining the AP
static const uint8_t ALARM_PIN = 6;  // red LED / active buzzer driver (active HIGH)
static const uint16_t MAX_CSI_BYTES = 256;  // HT40 worst case

static const uint8_t MSG_CSI = 0x01;
static const uint8_t MSG_ALERT = 0x04;  // host -> board, payload 1 byte (1 = on)

static const uint32_t ALARM_TIMEOUT_MS = 3000;  // fail-safe: host heartbeat is 1 s

struct CsiEvent {
  uint32_t ms;
  uint16_t len;
  int8_t rssi;
  int8_t data[MAX_CSI_BYTES];
};

static QueueHandle_t csiQueue = nullptr;
static volatile uint32_t dropped = 0;
static volatile uint32_t captured = 0;

// Runs in the Wi-Fi task: copy and leave. Never block, never print.
static void IRAM_ATTR onCsi(void *ctx, wifi_csi_info_t *info) {
  if (info == nullptr || info->buf == nullptr || info->len == 0) {
    return;
  }
  CsiEvent ev;
  ev.ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
  ev.len = (uint16_t)min((int)info->len, (int)MAX_CSI_BYTES);
  // ESP32 core 3.x: wifi_csi_info_t::rx_ctrl is a struct value, not a pointer.
  ev.rssi = (int8_t)info->rx_ctrl.rssi;
  memcpy(ev.data, info->buf, ev.len);

  if (xQueueSend(csiQueue, &ev, 0) != pdTRUE) {
    dropped++;
  } else {
    captured++;
  }
}

// ---------------------------------------------------------------------------
// ShadowSense frame writer (mirror of software/protocol.py)
// ---------------------------------------------------------------------------
static uint16_t crc16Ccitt(const uint8_t *data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t b = 0; b < 8; b++) {
      crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
  }
  return crc;
}

static uint16_t frameSeq = 0;

static void sendCsiFrame(const CsiEvent &ev) {
  uint8_t payload[8 + MAX_CSI_BYTES];
  size_t p = 0;

  payload[p++] = (uint8_t)(ev.ms & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 8) & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 16) & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 24) & 0xFF);
  payload[p++] = (uint8_t)ev.rssi;
  payload[p++] = (uint8_t)0;              // noise floor: not reported by CSI
  payload[p++] = (uint8_t)(ev.len / 2);   // subcarrier count
  memcpy(payload + p, ev.data, ev.len);
  p += ev.len;

  uint8_t header[5];
  header[0] = MSG_CSI;
  header[1] = (uint8_t)(frameSeq & 0xFF);
  header[2] = (uint8_t)(frameSeq >> 8);
  header[3] = (uint8_t)(p & 0xFF);
  header[4] = (uint8_t)(p >> 8);
  frameSeq++;

  // CRC covers type..payload, exactly like the host decoder expects.
  uint8_t body[5 + sizeof(payload)];
  memcpy(body, header, sizeof(header));
  memcpy(body + sizeof(header), payload, p);
  uint16_t crc = crc16Ccitt(body, sizeof(header) + p);

  uint8_t out[2 + sizeof(body) + 2];
  size_t n = 0;
  out[n++] = 0xAA;
  out[n++] = 0x55;
  memcpy(out + n, body, sizeof(header) + p);
  n += sizeof(header) + p;
  out[n++] = (uint8_t)(crc & 0xFF);
  out[n++] = (uint8_t)(crc >> 8);

  Serial.write(out, n);
}

// ---------------------------------------------------------------------------
// Host -> board ALERT frames (full duplex on the same USB CDC port)
// ---------------------------------------------------------------------------
static bool alarmOn = false;
static uint32_t alarmHeardMs = 0;
static uint8_t hostBuf[16];
static uint8_t hostLen = 0;

static void setBoardAlarm(bool on) {
  alarmHeardMs = millis();
  if (on == alarmOn) {
    return;  // heartbeat while already on: timestamp refreshed above
  }
  alarmOn = on;
  digitalWrite(ALARM_PIN, on ? HIGH : LOW);
}

static void dropHostByte() {
  if (hostLen > 1) {
    memmove(hostBuf, hostBuf + 1, hostLen - 1);
  }
  hostLen--;
}

static void pollHostCommands() {
  while (Serial.available() > 0) {
    int c = Serial.read();
    if (c < 0) break;
    if (hostLen < sizeof(hostBuf)) hostBuf[hostLen++] = (uint8_t)c;

    // Keep only a buffer that starts with sync AA 55.
    while (hostLen > 0) {
      if (hostBuf[0] != 0xAA) {
        dropHostByte();
      } else if (hostLen >= 2 && hostBuf[1] != 0x55) {
        dropHostByte();
      } else {
        break;
      }
    }
    if (hostLen < 7) continue;  // sync(2) + type(1) + seq(2) + len(2)
    uint8_t type = hostBuf[2];
    uint16_t plen = (uint16_t)hostBuf[5] | ((uint16_t)hostBuf[6] << 8);
    if (type != MSG_ALERT || plen != 1) {
      dropHostByte();
      continue;
    }
    const uint16_t total = 2 + 5 + 1 + 2;  // 10 bytes
    if (hostLen < total) continue;
    uint16_t crc = (uint16_t)hostBuf[total - 2] | ((uint16_t)hostBuf[total - 1] << 8);
    if (crc16Ccitt(hostBuf + 2, 5 + 1) != crc) {
      dropHostByte();
      continue;
    }
    setBoardAlarm(hostBuf[7] != 0);
    memmove(hostBuf, hostBuf + total, hostLen - total);
    hostLen -= total;
  }
}

static void serviceBoardAlarm() {
  if (alarmOn && (uint32_t)(millis() - alarmHeardMs) > ALARM_TIMEOUT_MS) {
    alarmOn = false;
    digitalWrite(ALARM_PIN, LOW);
  }
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  Serial.setTxTimeoutMs(0);  // never block the loop on a full USB buffer
  pinMode(LED_PIN, OUTPUT);
  pinMode(ALARM_PIN, OUTPUT);
  digitalWrite(ALARM_PIN, LOW);

  csiQueue = xQueueCreate(96, sizeof(CsiEvent));
  if (csiQueue == nullptr) {
    Serial.println("queue alloc failed");
    while (true) delay(1000);
  }

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(AP_SSID, AP_PASS);

  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    delay(200);
    digitalWrite(LED_PIN, !digitalRead(LED_PIN));
  }
  digitalWrite(LED_PIN, LOW);

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("AP join failed: check that board A is powered and on channel 6");
    while (true) delay(1000);
  }

  esp_wifi_set_ps(WIFI_PS_NONE);

  wifi_csi_config_t csi = {};
  csi.lltf_en = true;
  csi.htltf_en = true;
  csi.stbc_htltf2_en = true;
  csi.ltf_merge_en = true;
  csi.channel_filter_en = false;
  csi.manu_scale = false;

  esp_wifi_set_csi_config(&csi);
  esp_wifi_set_csi_rx_cb(&onCsi, nullptr);

  wifi_promiscuous_filter_t filter = {};
  filter.filter_mask = WIFI_PROMIS_FILTER_MASK_DATA;  // data frames only
  esp_wifi_set_promiscuous_filter(&filter);
  esp_wifi_set_promiscuous(true);
  esp_wifi_set_csi(true);

  // Status frames are plain ascii on the same port; the host ignores them.
  Serial.printf("csi ready channel=%u\n", WiFi.channel());
}

void loop() {
  pollHostCommands();
  serviceBoardAlarm();

  CsiEvent ev;
  uint16_t flushed = 0;

  while (xQueueReceive(csiQueue, &ev, 0) == pdTRUE) {
    sendCsiFrame(ev);
    if (++flushed >= 16) break;  // stay responsive to the queue
  }

  static uint32_t lastReport = 0;
  static uint32_t lastCount = 0;
  if (millis() - lastReport >= 5000) {
    uint32_t now = captured;
    Serial.printf("# csi=%lu rate=%lu/s dropped=%lu alarm=%d\n",
                  (unsigned long)now,
                  (unsigned long)((now - lastCount) / 5),
                  (unsigned long)dropped,
                  alarmOn ? 1 : 0);
    lastCount = now;
    lastReport = millis();
  }
}
