"""Wireless radar from a ceiling ESP32 arrives as UDP frames.

The same 16-byte AA 55 radar frame used on USB is sent over UDP 5556. These
tests cover the host side: choosing the UDP radar option, receiving and
validating frames, and ignoring corrupt datagrams.
"""

from __future__ import annotations

import socket
import time

import pytest

from software import protocol, sources


def _free_udp_port() -> int:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


def test_udp_radar_port_parsing():
    assert sources.UDP_RADAR_PORT == 5556
    assert sources.udp_radar_address() == "udp:5556"
    assert sources.parse_radar_udp_port("udp:5556") == 5556
    assert sources.parse_radar_udp_port("UDP") == sources.UDP_RADAR_PORT
    assert sources.parse_radar_udp_port(5557) == 5557
    assert sources.parse_radar_udp_port("COM5") is None
    assert sources.parse_radar_udp_port("/dev/ttyUSB0") is None
    assert sources.parse_radar_udp_port("none") is None
    assert sources.parse_radar_udp_port(None) is None
    with pytest.raises(ValueError):
        sources.parse_radar_udp_port("udp:0")
    with pytest.raises(ValueError):
        sources.parse_radar_udp_port("udp:not-a-port")


def test_radar_frames_arrive_over_udp_and_corrupt_datagrams_are_ignored():
    port = _free_udp_port()
    source = sources.SerialSource(radar_port=sources.udp_radar_address(port))
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        good = protocol.encode_radar(1234, presence=True, fall=True, motion=77, seq=9)
        assert len(good) == 16
        corrupt = bytearray(good)
        corrupt[-1] ^= 0xFF

        # A corrupt datagram must not produce a packet or poison the decoder.
        sender.sendto(bytes(corrupt), ("127.0.0.1", port))
        sender.sendto(good, ("127.0.0.1", port))

        radar = []
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not radar:
            csi, radar = source.read()
            assert not csi
            time.sleep(0.02)

        assert len(radar) == 1
        packet = radar[0]
        assert (packet.presence, packet.fall, packet.motion) == (True, True, 77)

        time.sleep(0.15)
        _, extra = source.read()
        assert not extra, "the corrupt datagram should not have produced a second packet"
    finally:
        source.close()
        sender.close()
        time.sleep(0.05)
