"""Binary framing shared by the ESP32 firmware and the Python host.

Frame layout (little endian):

    [0xAA 0x55] [type u8] [seq u16] [length u16] [payload ...] [crc16 u16]

CRC is CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) over
type..payload, i.e. everything after the sync word and before the CRC.

Payloads
--------
CSI   : <I b b B>  ts_ms u32, rssi i8, noise_floor i8, nsubs u8,
                    then nsubs * (imag i8, real i8)  -- ESP-IDF byte order
RADAR : <I B B B>  ts_ms u32, presence u8, fall u8, motion u8 (0-255)
STATUS: ascii text, e.g. b"csi ready nsubs=64"
ALERT : <B>        state u8 (1 = on, 0 = off) -- host -> board B only;
                    drives GPIO6 red LED / active buzzer on receiver boards
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

SOF = b"\xAA\x55"
MAX_PAYLOAD = 1024

TYPE_CSI = 0x01
TYPE_RADAR = 0x02
TYPE_STATUS = 0x03
TYPE_ALERT = 0x04

ALERT_OFF = 0
ALERT_ON = 1

_HEADER = struct.Struct("<BHH")
_CRC = struct.Struct("<H")
_CSI_HEAD = struct.Struct("<IbbB")
_RADAR = struct.Struct("<IBBB")

# Byte offsets inside a complete frame.
_SOF_LEN = len(SOF)
_BODY_OFFSET = _SOF_LEN  # type..payload, i.e. what the CRC covers
_PAYLOAD_OFFSET = _SOF_LEN + _HEADER.size

# A frame needs at least the sync word, the header and the CRC.
MIN_FRAME = _SOF_LEN + _HEADER.size + _CRC.size


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE. Mirrored in the firmware."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(msg_type: int, payload: bytes, seq: int = 0) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload too long: {len(payload)}")
    body = _HEADER.pack(msg_type, seq & 0xFFFF, len(payload)) + payload
    return SOF + body + _CRC.pack(crc16_ccitt(body))


def encode_csi(
    ts_ms: int, rssi: int, noise: int, csi_bytes: bytes, seq: int = 0
) -> bytes:
    """csi_bytes is the raw ESP-IDF buffer: imag, real, imag, real, ..."""
    nsubs = len(csi_bytes) // 2
    payload = _CSI_HEAD.pack(ts_ms & 0xFFFFFFFF, rssi, noise, min(nsubs, 255))
    return encode_frame(TYPE_CSI, payload + csi_bytes[: 255 * 2], seq)


def encode_radar(
    ts_ms: int, presence: bool, fall: bool, motion: int, seq: int = 0
) -> bytes:
    payload = _RADAR.pack(
        ts_ms & 0xFFFFFFFF, int(presence), int(fall), max(0, min(255, motion))
    )
    return encode_frame(TYPE_RADAR, payload, seq)


def encode_alert(on: bool, seq: int = 0) -> bytes:
    """Host -> board B command: turn the GPIO6 red LED / buzzer output on or off."""
    return encode_frame(TYPE_ALERT, bytes([ALERT_ON if on else ALERT_OFF]), seq)


def decode_alert(payload: bytes) -> bool:
    """Decode the 1-byte ALERT payload. Returns True when the alert is on."""
    if len(payload) != 1:
        raise ValueError("alert payload must be exactly 1 byte")
    return payload[0] != ALERT_OFF


@dataclass
class CsiFrame:
    ts_ms: int
    rssi: int
    noise: int
    amp: np.ndarray  # per-subcarrier amplitude
    phase: np.ndarray  # per-subcarrier phase (radians)


@dataclass
class RadarFrame:
    ts_ms: int
    presence: bool
    fall: bool
    motion: int


def decode_csi(payload: bytes) -> CsiFrame:
    if len(payload) < _CSI_HEAD.size:
        raise ValueError("short CSI payload")
    ts_ms, rssi, noise, nsubs = _CSI_HEAD.unpack_from(payload, 0)
    raw = np.frombuffer(payload, dtype=np.int8, offset=_CSI_HEAD.size)
    nsubs = min(nsubs, len(raw) // 2)
    if nsubs == 0:
        raise ValueError("empty CSI")
    pairs = raw[: nsubs * 2].reshape(nsubs, 2).astype(np.float32)
    imag, real = pairs[:, 0], pairs[:, 1]
    amp = np.hypot(imag, real)
    phase = np.arctan2(imag, real)
    return CsiFrame(ts_ms=ts_ms, rssi=rssi, noise=noise, amp=amp, phase=phase)


def decode_radar(payload: bytes) -> RadarFrame:
    if len(payload) < _RADAR.size:
        raise ValueError("short radar payload")
    ts_ms, presence, fall, motion = _RADAR.unpack_from(payload, 0)
    return RadarFrame(
        ts_ms=ts_ms, presence=bool(presence), fall=bool(fall), motion=int(motion)
    )


class FrameDecoder:
    """Incremental parser for a byte stream. Feed it chunks, get frames."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.frames = 0
        self.crc_errors = 0
        self.bad_lengths = 0

    def feed(self, data: bytes) -> list[tuple[int, bytes]]:
        self._buf.extend(data)
        out: list[tuple[int, bytes]] = []

        while True:
            start = self._buf.find(SOF)
            if start < 0:
                # Keep a trailing 0xAA: it may be the first half of a sync word.
                if self._buf.endswith(b"\xAA"):
                    del self._buf[:-1]
                else:
                    self._buf.clear()
                break
            if start:
                del self._buf[:start]
            if len(self._buf) < MIN_FRAME:
                break

            msg_type, _seq, length = _HEADER.unpack_from(self._buf, _SOF_LEN)
            if length > MAX_PAYLOAD:
                self.bad_lengths += 1
                del self._buf[:2]
                continue

            total = _SOF_LEN + _HEADER.size + length + _CRC.size
            if len(self._buf) < total:
                break

            body = bytes(self._buf[_BODY_OFFSET : _BODY_OFFSET + _HEADER.size + length])
            (crc,) = _CRC.unpack_from(self._buf, _BODY_OFFSET + _HEADER.size + length)
            if crc16_ccitt(body) != crc:
                self.crc_errors += 1
                del self._buf[:2]
                continue

            out.append((msg_type, bytes(self._buf[_PAYLOAD_OFFSET : _PAYLOAD_OFFSET + length])))
            self.frames += 1
            del self._buf[:total]

        return out
