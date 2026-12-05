/*
 * ShadowSense transmitter — board A
 *
 * Runs a soft access point and floods it with small UDP packets at 100 Hz.
 * Board B (the receiver) joins this AP, sits in promiscuous mode, and takes a
 * CSI snapshot of every packet it overhears. Nothing decrypts the payload; the
 * payload only has to exist so there is a frame to measure.
 *
 * Target: ESP32-S3 DevKit, Arduino ESP32 core 3.x
 *   Tools -> Board: ESP32S3 Dev Module
 *   Tools -> USB CDC On Boot: Enabled
 *   Tools -> PSRAM: OPI PSRAM (16 MB boards)
 *
 * Power this board from a USB power bank so the laptop only handles the
 * receiver's serial stream.
 */

#include <WiFi.h>
#include <WiFiUdp.h>

static const char *AP_SSID = "ShadowSense-AP";
static const char *AP_PASS = "shadowsense";   // >= 8 chars, WPA2
static const uint8_t AP_CHANNEL = 6;          // must match the receiver
static const uint16_t UDP_PORT = 5555;
static const uint32_t INTERVAL_MS = 10;       // 100 packets/s
static const uint32_t REPORT_EVERY = 2000;    // console status, not data

WiFiUDP udp;
IPAddress broadcast;
uint32_t sent = 0;
uint32_t lastSent = 0;
uint32_t lastReport = 0;
uint8_t seq = 0;

void setup() {
  Serial.begin(115200);
  delay(200);

  WiFi.persistent(false);
  WiFi.mode(WIFI_AP);
  // 4 stations is plenty: one receiver, plus a phone for checking the AP.
  WiFi.softAP(AP_SSID, AP_PASS, AP_CHANNEL, /*hidden=*/0, /*max_conn=*/4);
  WiFi.setTxPower(WIFI_POWER_19_5dBm);
  delay(300);

  broadcast = WiFi.softAPIP();
  broadcast[3] = 255;  // 192.168.4.255

  udp.begin(UDP_PORT);

  Serial.printf("ShadowSense TX\n");
  Serial.printf("AP      : %s (ch %u)\n", AP_SSID, AP_CHANNEL);
  Serial.printf("IP      : %s\n", WiFi.softAPIP().toString().c_str());
  Serial.printf("Target  : %s:%u every %lu ms\n",
                broadcast.toString().c_str(), UDP_PORT,
                (unsigned long)INTERVAL_MS);
}

void loop() {
  uint32_t now = millis();
  if (now - lastSent < INTERVAL_MS) {
    return;
  }
  lastSent = now;

  // 20 bytes: timestamp + counter. Kept short so the airtime per packet stays
  // low and the channel is not saturated.
  uint8_t packet[20];
  memcpy(packet, &now, sizeof(now));
  packet[4] = seq++;
  for (size_t i = 5; i < sizeof(packet); i++) {
    packet[i] = (uint8_t)(i * 17);
  }

  udp.beginPacket(broadcast, UDP_PORT);
  udp.write(packet, sizeof(packet));
  udp.endPacket();
  sent++;

  if (now - lastReport >= REPORT_EVERY) {
    lastReport = now;
    Serial.printf("sent=%lu stations=%u\n", (unsigned long)sent,
                  (unsigned)WiFi.softAPgetStationNum());
  }
}
