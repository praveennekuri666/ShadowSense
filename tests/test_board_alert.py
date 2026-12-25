"""Host -> receiver board B alert frames drive GPIO 6's red LED / buzzer.

The frame is written on board B's CSI serial port (its USB COM port in every
Option). These tests use a fake pyserial port and pin the wire bytes, the 1 s
heartbeat, the OFF frame on acknowledge/close, and failure isolation.
"""

from __future__ import annotations

import threading
import time

import serial

from software import protocol, sources


class FakeSerial:
    def __init__(self, fail_write: bool = False) -> None:
        self.writes: list[bytes] = []
        self.fail_write = fail_write
        self._release = threading.Event()

    def read(self, _size: int) -> bytes:
        self._release.wait(0.005)
        return b""

    def write(self, data: bytes) -> int:
        if self.fail_write:
            raise OSError("port disconnected")
        self.writes.append(bytes(data))
        return len(data)

    def close(self) -> None:
        self._release.set()


def _source(monkeypatch, fake: FakeSerial) -> sources.SerialSource:
    monkeypatch.setattr(serial, "Serial", lambda *args, **kwargs: fake)
    return sources.SerialSource(csi_port="COM_FAKE", radar_port=None)


def test_alert_frames_are_sent_with_heartbeat_and_off(monkeypatch):
    fake = FakeSerial()
    source = _source(monkeypatch, fake)
    try:
        assert source.set_board_alert(True, now=100.0) is True
        assert fake.writes == [protocol.encode_alert(True, seq=1)]

        # Same state within the heartbeat period: no extra serial traffic.
        assert source.set_board_alert(True, now=100.5) is False
        assert len(fake.writes) == 1

        # After 1 s the ON frame is repeated so the firmware timeout resets.
        assert source.set_board_alert(True, now=101.0) is True
        assert fake.writes[-1] == protocol.encode_alert(True, seq=2)

        assert source.set_board_alert(False, now=101.1) is True
        assert fake.writes[-1] == protocol.encode_alert(False, seq=3)
        assert source.set_board_alert(False, now=102.0) is False
        assert len(fake.writes) == 3
    finally:
        source.close()
    assert len(fake.writes) == 3  # already off: close sends nothing extra


def test_close_releases_the_board_alarm(monkeypatch):
    fake = FakeSerial()
    source = _source(monkeypatch, fake)
    assert source.set_board_alert(True, now=10.0) is True
    source.close()
    assert fake.writes[-1] == protocol.encode_alert(False, seq=2)


def test_alert_is_a_noop_without_a_csi_serial_port():
    source = object.__new__(sources.SerialSource)
    source._csi_serial = None
    assert source.set_board_alert(True) is False


def test_write_failure_does_not_crash_and_is_reported(monkeypatch):
    fake = FakeSerial(fail_write=True)
    source = _source(monkeypatch, fake)
    try:
        assert source.set_board_alert(True, now=10.0) is False
        assert any("alert:" in error for error in source.errors)

        # A dead port must not latch the alert as sent; once it works again the
        # command goes out.
        fake.fail_write = False
        assert source.set_board_alert(True, now=10.5) is True
        assert fake.writes[-1] == protocol.encode_alert(True, seq=2)
    finally:
        source.close()
