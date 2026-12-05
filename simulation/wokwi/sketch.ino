/*
 * ShadowSense - Wokwi bench build (board B, receiver_merged)
 * ---------------------------------------------------------
 * This is NOT the flight firmware. It is a simulation build for the Wokwi
 * circuit bench, where the ESP32-S3, the LED, the UART pins and the logic
 * analyzer are real simulated hardware, but the two sensors are not:
 *
 *   * Wokwi has no C1001 mmWave radar model, and
 *   * Wokwi does not implement ESP32 Wi-Fi CSI capture.
 *
 * Everything that can be kept identical is kept identical:
 *
 *   pins             GPIO4 = radar RX, GPIO5 = radar TX, GPIO7 = status LED
 *   radar link       115200 8N1 on UART1
 *   host link        921600 USB CDC
 *   frame layout     AA 55 | type | seq | len | payload | CRC-16/CCITT-FALSE
 *   payloads         CSI: <I b b B> + (imag, real) * nsubs
 *                    RADAR: <I B B B> ts, presence, fall, motion
 *   scenario         the same 62 s script as software/sources.py
 *
 * What is substituted:
 *
 *   * CSI bytes are generated in firmware with the same motion envelope as
 *     the Python simulator (idle / walk / sit / fall / bend), quantised to
 *     int8 so the host's protocol decoder sees a realistic buffer.
 *   * Radar values are scripted, and a tiny 8-byte poll frame is sent on
 *     UART1 TX every 200 ms. The diagram has a bench jumper GPIO5 -> GPIO4,
 *     so the poll is read back on UART1 RX. That proves the pin map, baud
 *     rate and UART are alive without a C1001. Remove the jumper and the
 *     firmware still runs, but reports "no-echo".
 *
 * Every complete host frame is printed as one base64 line:
 *
 *     @F <base64 of the exact AA55...CRC frame>
 *
 * The serial monitor is text-only, so base64 keeps the bytes intact for
 * simulation/wokwi/replay.py, which decodes them with software/protocol.py
 * and runs the real windowizer, detector and fusion engine.
 *
 * Board: ESP32-S3-DevKitC-1 (Wokwi part board-esp32-s3-devkitc-1)
 * USB CDC on boot: enabled (serialInterface USB_SERIAL_JTAG in diagram.json)
 */

#include <Arduino.h>
#include <math.h>
#include <string.h>

#ifndef ESP32
#error "This sketch targets the ESP32-S3 (Wokwi board-esp32-s3-devkitc-1)"
#endif

// ---- host link: the USB CDC port, whichever way the build exposes it ------
// The flight firmware sets "USB CDC On Boot: Enabled" in the IDE, which makes
// Serial == USBSerial (HWCDC) and sends frames over USB.
//
// The Wokwi web editor compiles with that option off, so there Serial is UART0
// (GPIO43/44) and would print to nothing. The board attribute
// serialInterface: USB_SERIAL_JTAG wires the USB peripheral to the serial
// monitor, so the sketch has to use USBSerial explicitly there.
//
// One name, HOST, so the framing and reporting code is identical in both.
#if ARDUINO_USB_CDC_ON_BOOT
#define HOST Serial  // flight firmware: Serial is the USB CDC port
#elif defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE
// Wokwi's web build leaves CDC-on-boot off, so the core declares no USB CDC
// instance. The HWCDC class is still there, so make one and use it.
#include "HWCDC.h"
static HWCDC hostUsb;
#define HOST hostUsb
#else
#error "No USB CDC port: use an ESP32-S3/C3/C6 board with USB Serial/JTAG"
#endif

// ---- pins and rates: mirror of firmware/receiver_merged/receiver_merged.ino
static const uint32_t SERIAL_BAUD = 921600;
static const uint8_t LED_PIN = 7;
static const uint8_t MSG_CSI = 0x01;
static const uint8_t MSG_RADAR = 0x02;
static const uint16_t MAX_CSI_BYTES = 256;

static const uint32_t RADAR_BAUD = 115200;
static const int RADAR_RX_PIN = 4;  // ESP32 RX <- C1001 TX
static const int RADAR_TX_PIN = 5;  // ESP32 TX -> C1001 RX
static const uint16_t INSTALL_HEIGHT_CM = 270;
static const uint32_t RADAR_SAMPLE_MS = 200;  // 5 Hz

static const uint8_t CSI_SUBCARRIERS = 64;
static const float CSI_RATE_HZ = 100.0f;
static const uint32_t CSI_PERIOD_US = (uint32_t)(1000000.0f / CSI_RATE_HZ);

// CSI is generated at 100 Hz like the firmware, but only every Nth frame is
// printed: 6201 base64 lines over 62 s would swamp the Wokwi serial monitor.
// N=2 -> 50 Hz on the wire, still five times the 10 Hz top of the detector's
// band (config.BAND_HIGH_HZ), and 100 samples in every 2 s window. Set to 1
// for the full 100 Hz (a ~1.2 MB log).
static const uint8_t SIM_DUMP_DIV = 2;

// 0 = one 62 s pass, then a final SUMMARY and stop (deterministic log).
// 1 = keep looping for a live demo; the host replay only needs one pass.
static const uint8_t SIM_LOOP = 0;

// ---- scenario: same durations as software/sources.py SCENARIO -------------
struct Segment {
  const char *name;
  float seconds;
};

static const Segment SCENARIO[] = {
    {"idle", 8.0f}, {"walk", 8.0f}, {"sit", 4.0f},  {"idle", 5.0f},
    {"fall", 8.0f}, {"idle", 6.0f}, {"bend", 5.0f}, {"idle", 6.0f},
    {"walk", 6.0f}, {"idle", 6.0f},
};
static const uint8_t SEGMENT_COUNT = sizeof(SCENARIO) / sizeof(SCENARIO[0]);
static const float SCENARIO_TOTAL = 62.0f;  // sum of the table above

// ---- state ----------------------------------------------------------------
static float cosPhi[CSI_SUBCARRIERS];
static float sinPhi[CSI_SUBCARRIERS];

static uint32_t t0Us = 0;
static uint32_t nextCsiUs = 0;
static uint32_t lastRadarMs = 0;
static uint32_t lastStatusMs = 0;

static uint32_t csiGen = 0;
static uint32_t csiDump = 0;
static uint32_t radarFrames = 0;
static uint32_t fallFrames = 0;
static uint32_t bendFrames = 0;
static uint32_t lastCsiGen = 0;
static uint32_t lastCsiDump = 0;
static uint32_t lastCycle = 1;
static const char *lastState = "";
static bool runFinished = false;

static uint32_t rngState = 0x5EED1234u;

struct CsiSample {
  uint32_t ms;
  int8_t rssi;
  uint8_t nsubs;
  int8_t data[2 * CSI_SUBCARRIERS];
};

struct RadarSample {
  bool presence;
  bool fall;
  uint8_t motion;
};

// ---- small helpers --------------------------------------------------------
static float noise01() {  // uniform -1 .. +1, cheap xorshift32
  rngState ^= rngState << 13;
  rngState ^= rngState >> 17;
  rngState ^= rngState << 5;
  return ((float)(rngState & 0xFFFFu) / 32767.5f) - 1.0f;
}

static const char *stateAt(float t, float *tIn) {
  float u = fmodf(t, SCENARIO_TOTAL);
  if (u < 0.0f) u += SCENARIO_TOTAL;
  for (uint8_t i = 0; i < SEGMENT_COUNT; i++) {
    if (u < SCENARIO[i].seconds) {
      *tIn = u;
      return SCENARIO[i].name;
    }
    u -= SCENARIO[i].seconds;
  }
  *tIn = 0.0f;
  return "idle";
}

static float motionLevel(const char *state, float tIn) {
  if (strcmp(state, "idle") == 0) return 0.04f;
  if (strcmp(state, "walk") == 0)
    return 0.75f + 0.08f * sinf(2.0f * PI * 0.7f * tIn);
  if (strcmp(state, "sit") == 0) return fmaxf(0.10f, 0.45f - 0.09f * tIn);
  if (strcmp(state, "fall") == 0) {
    if (tIn < 1.2f) return 1.6f;  // impact
    if (tIn < 3.0f) return fmaxf(0.05f, 1.6f - 0.85f * (tIn - 1.2f));
    return 0.03f;  // on the floor, not moving
  }
  if (strcmp(state, "bend") == 0) {
    if (tIn < 0.5f) return 0.9f;
    if (tIn < 1.6f) return 0.30f;
    return 0.05f;
  }
  return 0.04f;
}

// ---- framing: same layout and CRC as software/protocol.py -----------------
static uint16_t crc16Ccitt(const uint8_t *data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t b = 0; b < 8; b++) {
      crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021)
                           : (uint16_t)(crc << 1);
    }
  }
  return crc;
}

static uint16_t frameSeq = 0;

static void printFrameB64(const uint8_t *data, size_t len) {
  static const char tbl[] =
      "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  char out[4 * ((MAX_CSI_BYTES + 16) / 3) + 4];
  size_t o = 0;

  for (size_t i = 0; i < len; i += 3) {
    uint32_t v = (uint32_t)data[i] << 16;
    if (i + 1 < len) v |= (uint32_t)data[i + 1] << 8;
    if (i + 2 < len) v |= (uint32_t)data[i + 2];
    out[o++] = tbl[(v >> 18) & 0x3F];
    out[o++] = tbl[(v >> 12) & 0x3F];
    out[o++] = (i + 1 < len) ? tbl[(v >> 6) & 0x3F] : '=';
    out[o++] = (i + 2 < len) ? tbl[v & 0x3F] : '=';
  }

  HOST.print("@F ");
  HOST.write((const uint8_t *)out, o);
  HOST.println();
}

static void emitFrame(uint8_t type, const uint8_t *payload, uint16_t payloadLen) {
  uint8_t frame[2 + 5 + MAX_CSI_BYTES + 2];
  uint16_t p = 0;

  frame[p++] = 0xAA;
  frame[p++] = 0x55;
  frame[p++] = type;
  frame[p++] = (uint8_t)(frameSeq & 0xFF);
  frame[p++] = (uint8_t)(frameSeq >> 8);
  frame[p++] = (uint8_t)(payloadLen & 0xFF);
  frame[p++] = (uint8_t)(payloadLen >> 8);
  memcpy(frame + p, payload, payloadLen);
  p += payloadLen;

  uint16_t crc = crc16Ccitt(frame + 2, 5 + payloadLen);
  frame[p++] = (uint8_t)(crc & 0xFF);
  frame[p++] = (uint8_t)(crc >> 8);
  frameSeq++;

  printFrameB64(frame, p);
}

static void sendCsiFrame(const CsiSample &s) {
  uint8_t payload[7 + 2 * CSI_SUBCARRIERS];
  uint16_t p = 0;

  payload[p++] = (uint8_t)(s.ms & 0xFF);
  payload[p++] = (uint8_t)((s.ms >> 8) & 0xFF);
  payload[p++] = (uint8_t)((s.ms >> 16) & 0xFF);
  payload[p++] = (uint8_t)((s.ms >> 24) & 0xFF);
  payload[p++] = (uint8_t)s.rssi;
  payload[p++] = 0;  // noise floor: not reported by CSI
  payload[p++] = s.nsubs;
  memcpy(payload + p, s.data, (size_t)s.nsubs * 2);
  p += (uint16_t)s.nsubs * 2;

  emitFrame(MSG_CSI, payload, p);
}

static void sendRadarFrame(bool presence, bool fall, uint8_t motion) {
  uint32_t ms = millis();
  uint8_t payload[7] = {(uint8_t)(ms & 0xFF),  (uint8_t)((ms >> 8) & 0xFF),
                        (uint8_t)((ms >> 16) & 0xFF),
                        (uint8_t)((ms >> 24) & 0xFF),
                        (uint8_t)(presence ? 1 : 0), (uint8_t)(fall ? 1 : 0),
                        motion};
  emitFrame(MSG_RADAR, payload, sizeof(payload));
}

// ---- UART1 radar link -----------------------------------------------------
// 8-byte bench poll: A5 5A presence fall motion seq crc8 00
// The real firmware talks DFRobot_HumanDetection to a C1001. Wokwi cannot run
// that library or model the module, so this is a link test only.
static uint8_t crc8(const uint8_t *d, size_t n) {
  uint8_t c = 0;
  for (size_t i = 0; i < n; i++) {
    c ^= d[i];
    for (uint8_t b = 0; b < 8; b++)
      c = (c & 0x80) ? (uint8_t)((c << 1) ^ 0x07) : (uint8_t)(c << 1);
  }
  return c;
}

static uint8_t radarSeq = 0;
static uint32_t radarPolls = 0;
static uint32_t radarEchoes = 0;
static bool radarLinkOk = false;

static void radarSend(const RadarSample &s) {
  uint8_t f[8] = {0xA5,
                  0x5A,
                  (uint8_t)(s.presence ? 1 : 0),
                  (uint8_t)(s.fall ? 1 : 0),
                  s.motion,
                  radarSeq,
                  0,
                  0};
  f[6] = crc8(f, 6);
  Serial1.write(f, sizeof(f));
  radarSeq++;
  radarPolls++;
}

static void radarPump() {
  static uint8_t buf[8];
  static uint8_t n = 0;

  while (Serial1.available() > 0) {
    uint8_t b = (uint8_t)Serial1.read();
    if (n == 0 && b != 0xA5) continue;
    buf[n++] = b;
    if (n == 8) {
      if (buf[1] == 0x5A && buf[6] == crc8(buf, 6)) {
        radarEchoes++;
        radarLinkOk = true;
      }
      n = 0;
    }
  }
}

// ---- synthetic CSI --------------------------------------------------------
static void makeCsi(float t, CsiSample &s) {
  float tIn = 0.0f;
  const char *state = stateAt(t, &tIn);
  float mot = motionLevel(state, tIn);
  float phase = 2.0f * PI * 1.4f * t;
  float w1 = sinf(phase);
  float w2 = sinf(2.2f * phase + 0.4f);
  float rssiF = -45.0f - 6.0f * mot + 2.0f * noise01();

  s.ms = millis();
  s.rssi = (int8_t)constrain((int)lroundf(rssiF), -90, -20);
  s.nsubs = CSI_SUBCARRIERS;

  for (uint8_t i = 0; i < CSI_SUBCARRIERS; i++) {
    float base = 1.0f + 0.06f * noise01();
    float gain = 0.5f + 0.5f * cosPhi[i];
    float amp = base + mot * gain * (0.30f * w1 + 0.12f * w2);
    // Same 1.4 Hz shared oscillation as software/sources.py. Scale to int8
    // so the wire format is realistic; ratios, and therefore the detector,
    // are scale-invariant.
    float re = amp * 40.0f * cosPhi[i];
    float im = amp * 40.0f * sinPhi[i];
    s.data[2 * i] = (int8_t)constrain((int)lroundf(im), -127, 127);      // imag
    s.data[2 * i + 1] = (int8_t)constrain((int)lroundf(re), -127, 127);  // real
  }
}

// ---- reporting ------------------------------------------------------------
static void printSummary(uint32_t cycle) {
  HOST.printf(
      "SUMMARY cycle=%lu csi_gen=%lu csi_dump=%lu radar=%lu fall_frames=%lu "
      "bend_frames=%lu polls=%lu echoes=%lu uart_loop=%s\n",
      (unsigned long)cycle, (unsigned long)csiGen, (unsigned long)csiDump,
      (unsigned long)radarFrames, (unsigned long)fallFrames,
      (unsigned long)bendFrames, (unsigned long)radarPolls,
      (unsigned long)radarEchoes, radarLinkOk ? "ok" : "no-echo");

  csiGen = 0;
  csiDump = 0;
  radarFrames = 0;
  fallFrames = 0;
  bendFrames = 0;
  radarPolls = 0;
  radarEchoes = 0;
  lastCsiGen = 0;
  lastCsiDump = 0;
}

static void finishRun() {
  HOST.println("# scenario complete");
  printSummary(lastCycle);
  HOST.println("# SIM DONE");
  digitalWrite(LED_PIN, LOW);
  runFinished = true;
}

void setup() {
  HOST.begin(SERIAL_BAUD);
  // The flight firmware uses setTxTimeoutMs(0). Here each host frame is one
  // base64 *line*, so a short write would corrupt the line instead of just
  // costing a frame. A small timeout lets the monitor drain; if no monitor is
  // attached the USB CDC write returns immediately anyway.
  HOST.setTxTimeoutMs(20);
  delay(200);  // let USB CDC enumerate

  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  for (uint8_t i = 0; i < CSI_SUBCARRIERS; i++) {
    float phi = 2.0f * PI * i / CSI_SUBCARRIERS;
    cosPhi[i] = cosf(phi);
    sinPhi[i] = sinf(phi);
  }

  HOST.println();
  HOST.println("# ShadowSense Wokwi bench - SIMULATION BUILD");
  HOST.println("# NOT flight firmware: synthetic CSI, scripted radar");
  HOST.printf("# pins radar_rx=%d radar_tx=%d led=%d radar_baud=%lu usb_baud=%lu\n",
                RADAR_RX_PIN, RADAR_TX_PIN, LED_PIN, (unsigned long)RADAR_BAUD,
                (unsigned long)SERIAL_BAUD);
  HOST.printf("# csi nsubs=%u gen_hz=%.0f dump_div=%u\n",
                (unsigned)CSI_SUBCARRIERS, CSI_RATE_HZ, (unsigned)SIM_DUMP_DIV);
  HOST.printf("# radar height=%ucm sample_ms=%lu\n",
                (unsigned)INSTALL_HEIGHT_CM, (unsigned long)RADAR_SAMPLE_MS);

  float total = 0.0f;
  for (uint8_t i = 0; i < SEGMENT_COUNT; i++) total += SCENARIO[i].seconds;
  HOST.printf("# scenario total=%.0fs expected_one_fall_one_bend\n", total);

  // CRC-16/CCITT-FALSE check vector: "123456789" -> 0x29B1
  const uint8_t vec[] = "123456789";
  uint16_t crc = crc16Ccitt(vec, 9);
  HOST.printf("# crc16 selftest %s (0x%04X)\n", crc == 0x29B1 ? "ok" : "FAIL",
                crc);

  // UART1 + bench loopback (GPIO5 -> GPIO4 in diagram.json)
  Serial1.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
  delay(50);
  while (Serial1.available() > 0) Serial1.read();
  for (uint8_t i = 0; i < 3; i++) {
    RadarSample s = {true, false, 0};
    radarSend(s);
    delay(3);
    radarPump();
  }
  HOST.printf("# radar uart loopback: %s (polls=%lu echoes=%lu)\n",
                radarLinkOk ? "ok" : "NO ECHO - check GPIO5->GPIO4 jumper",
                (unsigned long)radarPolls, (unsigned long)radarEchoes);

  // Same visual as the receiver joining the AP: blink, then leave the LED off.
  for (uint8_t i = 0; i < 5; i++) {
    digitalWrite(LED_PIN, HIGH);
    delay(120);
    digitalWrite(LED_PIN, LOW);
    delay(120);
  }

  radarPolls = 0;
  radarEchoes = 0;

  HOST.println("# csi ready (synthetic) channel=6");
  HOST.printf("# radar ready height=%ucm (scripted)\n",
                (unsigned)INSTALL_HEIGHT_CM);
  HOST.println("# SIM READY");

  t0Us = micros();
  nextCsiUs = t0Us;
  lastRadarMs = millis();
  lastStatusMs = millis();
}

void loop() {
  if (runFinished) {
    delay(250);
    return;
  }

  uint32_t nowUs = micros();
  uint32_t nowMs = millis();
  uint8_t generated = 0;

  while ((int32_t)(nowUs - nextCsiUs) >= 0 && generated < 8) {
    float t = (float)(nextCsiUs - t0Us) / 1000000.0f;

    if (!SIM_LOOP && t >= SCENARIO_TOTAL) {
      finishRun();
      return;
    }

    uint32_t cycle = (uint32_t)(t / SCENARIO_TOTAL) + 1;
    if (cycle != lastCycle) {
      printSummary(lastCycle);
      lastCycle = cycle;
    }

    float tIn = 0.0f;
    const char *state = stateAt(t, &tIn);
    if (strcmp(state, lastState) != 0) {
      if (lastState[0] != '\0')
        HOST.printf("EVENT %s_end t_ms=%lu\n", lastState,
                      (unsigned long)millis());
      HOST.printf("EVENT %s_start t_ms=%lu\n", state, (unsigned long)millis());
      lastState = state;
    }

    CsiSample s;
    makeCsi(t, s);
    csiGen++;
    if ((csiGen % SIM_DUMP_DIV) == 0) {
      sendCsiFrame(s);
      csiDump++;
    }

    nextCsiUs += CSI_PERIOD_US;
    generated++;
  }

  if (generated == 8 && (int32_t)(nowUs - nextCsiUs) >= 0) {
    nextCsiUs = nowUs;  // drop the backlog rather than emit a burst
  }

  if (nowMs - lastRadarMs >= RADAR_SAMPLE_MS) {
    lastRadarMs += RADAR_SAMPLE_MS;
    float t = (float)(nowMs * 1000ULL - t0Us) / 1000000.0f;
    float tIn = 0.0f;
    const char *state = stateAt(t, &tIn);
    float mot = motionLevel(state, tIn);

    RadarSample s;
    s.presence = true;
    s.fall = (strcmp(state, "fall") == 0);
    s.motion = (uint8_t)constrain((int)lroundf(mot * 255.0f), 0, 255);

    radarSend(s);
    sendRadarFrame(s.presence, s.fall, s.motion);
    radarFrames++;
    if (s.fall) fallFrames++;
    if (strcmp(state, "bend") == 0) bendFrames++;
  }

  radarPump();

  if (nowMs - lastStatusMs >= 5000) {
    float dt = (float)(nowMs - lastStatusMs) / 1000.0f;
    if (dt < 0.001f) dt = 0.001f;
    float t = (float)(nowMs * 1000ULL - t0Us) / 1000000.0f;
    float tIn = 0.0f;
    const char *state = stateAt(t, &tIn);
    HOST.printf(
        "# t=%.1fs state=%s csi_gen=%lu (%.0f/s) dump=%lu (%.0f/s) radar=%lu "
        "loop=%s polls=%lu echoes=%lu\n",
        t, state, (unsigned long)csiGen, (csiGen - lastCsiGen) / dt,
        (unsigned long)csiDump, (csiDump - lastCsiDump) / dt,
        (unsigned long)radarFrames, radarLinkOk ? "ok" : "no-echo",
        (unsigned long)radarPolls, (unsigned long)radarEchoes);
    lastStatusMs = nowMs;
    lastCsiGen = csiGen;
    lastCsiDump = csiDump;
  }
}
