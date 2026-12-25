"""Framing must be byte-identical on both sides of the USB cable.

The firmware reimplements CRC-16 and the header layout by hand, so these tests
pin the exact contract. If one changes, the other must too.
"""

from __future__ import annotations

import numpy as np

from software import protocol


def test_crc_matches_the_ccitt_false_check_value():
    # The published check value for CRC-16/CCITT-FALSE over "123456789".
    assert protocol.crc16_ccitt(b"123456789") == 0x29B1


def test_csi_round_trip_preserves_amplitude():
    # ESP-IDF order is (imag, real) per subcarrier.
    pairs = [(3, 4), (0, -5), (-7, 0), (1, 1)]
    raw = b"".join(bytes([i & 0xFF, r & 0xFF]) for i, r in pairs)
    frame = protocol.encode_csi(ts_ms=1234, rssi=-42, noise=-90, csi_bytes=raw)

    decoder = protocol.FrameDecoder()
    messages = decoder.feed(frame)
    assert len(messages) == 1
    msg_type, payload = messages[0]
    assert msg_type == protocol.TYPE_CSI

    parsed = protocol.decode_csi(payload)
    assert parsed.ts_ms == 1234
    assert parsed.rssi == -42
    assert parsed.noise == -90
    np.testing.assert_allclose(parsed.amp, [5.0, 5.0, 7.0, np.sqrt(2)], rtol=1e-6)
    np.testing.assert_allclose(parsed.phase[0], np.arctan2(3, 4), rtol=1e-6)


def test_radar_round_trip():
    decoder = protocol.FrameDecoder()
    messages = decoder.feed(protocol.encode_radar(ts_ms=99, presence=True, fall=True, motion=200))
    assert len(messages) == 1
    parsed = protocol.decode_radar(messages[0][1])
    assert parsed.presence is True
    assert parsed.fall is True
    assert parsed.motion == 200


def test_decoder_reassembles_a_frame_split_across_reads():
    # A 4096-byte serial read can end mid-frame; the decoder must wait, not drop.
    frame = protocol.encode_radar(ts_ms=7, presence=True, fall=False, motion=3)
    decoder = protocol.FrameDecoder()

    assert decoder.feed(frame[:4]) == []
    assert decoder.feed(frame[4:-1]) == []
    messages = decoder.feed(frame[-1:])
    assert len(messages) == 1
    assert decoder.frames == 1


def test_decoder_resynchronises_after_garbage():
    decoder = protocol.FrameDecoder()
    noisy = b"\x00\xff\xaa\x13junk" + protocol.encode_radar(1, False, True, 9)
    messages = decoder.feed(noisy)
    assert len(messages) == 1
    assert protocol.decode_radar(messages[0][1]).fall is True


def test_bad_crc_is_counted_not_used():
    frame = bytearray(protocol.encode_radar(1, True, True, 5))
    frame[-1] ^= 0xFF  # corrupt the high CRC byte
    decoder = protocol.FrameDecoder()
    assert decoder.feed(bytes(frame)) == []
    assert decoder.crc_errors == 1
    assert decoder.frames == 0


def test_two_frames_in_one_read_both_survive():
    decoder = protocol.FrameDecoder()
    stream = protocol.encode_radar(1, True, False, 1) + protocol.encode_radar(2, False, True, 2)
    assert len(decoder.feed(stream)) == 2


def test_alert_round_trip_is_one_byte_host_to_board():
    # The firmware parser expects exactly this framing: AA 55 04 seq(2)
    # len=1 state crc(2), 10 bytes in total.
    decoder = protocol.FrameDecoder()
    on = protocol.encode_alert(True, seq=5)
    assert len(on) == 10
    assert on[:2] == b"\xAA\x55"
    assert on[2] == protocol.TYPE_ALERT
    assert on[5:7] == b"\x01\x00"

    messages = decoder.feed(on + protocol.encode_alert(False, seq=6))
    assert [(kind, protocol.decode_alert(payload)) for kind, payload in messages] == [
        (protocol.TYPE_ALERT, True),
        (protocol.TYPE_ALERT, False),
    ]


def test_alert_payload_must_be_exactly_one_byte():
    import pytest

    for bad in (b"", b"\x01\x00"):
        with pytest.raises(ValueError):
            protocol.decode_alert(bad)
