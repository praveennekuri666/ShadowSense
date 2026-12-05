"""Replay a Wokwi serial log through the real ShadowSense pipeline.

The Wokwi sketch prints every host frame as one base64 line:

    @F <base64 of AA 55 ... CRC>

This script decodes those lines with ``software/protocol.py`` and feeds the
resulting packets to the same windowizer, detector and fusion engine that
``run_sim.py`` uses. It is the bridge between the circuit simulation and the
software verification: the frames are produced by the simulated firmware, but
they are parsed and judged by the real host code.

Usage
-----
    python simulation/wokwi/replay.py --log wokwi-serial.log
    python simulation/wokwi/replay.py --log wokwi-serial.log --require-loopback

The log comes from the Wokwi serial monitor or from:

    wokwi-cli . --timeout 70000 --serial-log-file wokwi-serial.log

A log that contains one full 62 s scenario should confirm the fall once and
never confirm during bending. Synthetic data is never written to ``dataset/``.
"""

from __future__ import annotations

import argparse
import base64
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from software import protocol  # noqa: E402
from software.fusion import State  # noqa: E402
from software.pipeline import Engine  # noqa: E402
from software.sources import CsiPacket, RadarPacket  # noqa: E402

EVENT_RE = re.compile(r"EVENT\s+(\w+)\s+t_ms=(\d+)")
SUMMARY_RE = re.compile(r"SUMMARY\s+(.*)$")
KV_RE = re.compile(r"(\w+)=([^\s]+)")
B64_LINE = re.compile(r"^[A-Za-z0-9+/=]+$")


@dataclass
class ParsedLog:
    frames: list[tuple[int, bytes]] = field(default_factory=list)
    events: dict[str, float] = field(default_factory=dict)
    summary: dict[str, str] = field(default_factory=dict)
    bad_lines: int = 0
    crc_errors: int = 0
    bad_lengths: int = 0


def parse_log(lines: list[str]) -> ParsedLog:
    """Parse a Wokwi serial log without assuming clean line boundaries."""
    out = ParsedLog()
    decoder = protocol.FrameDecoder()
    pending: str | None = None

    def flush() -> None:
        nonlocal pending
        if pending is None:
            return
        try:
            raw = base64.b64decode(pending, validate=True)
        except Exception:  # noqa: BLE001 - a corrupt line must not kill the replay
            out.bad_lines += 1
            pending = None
            return
        out.frames.extend(decoder.feed(raw))
        pending = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        idx = line.find("@F ")
        if idx >= 0:
            flush()
            pending = line[idx + 3 :].strip()
            continue

        # Some serial monitors wrap long lines. A continuation is pure base64
        # and carries no prefix of its own.
        if pending is not None and B64_LINE.fullmatch(line):
            pending += line
            continue

        flush()

        match = EVENT_RE.search(line)
        if match:
            out.events[match.group(1)] = int(match.group(2)) / 1000.0
            continue

        match = SUMMARY_RE.search(line)
        if match:
            out.summary = dict(KV_RE.findall(match.group(1)))
            break

    flush()
    out.crc_errors = decoder.crc_errors
    out.bad_lengths = decoder.bad_lengths
    return out


def _packets(frames: list[tuple[int, bytes]]) -> tuple[list[CsiPacket], list[RadarPacket]]:
    csi: list[CsiPacket] = []
    radar: list[RadarPacket] = []

    for msg_type, payload in frames:
        try:
            if msg_type == protocol.TYPE_CSI:
                frame = protocol.decode_csi(payload)
                csi.append(
                    CsiPacket(
                        ts=frame.ts_ms / 1000.0,
                        amp=frame.amp,
                        rssi=frame.rssi,
                        synthetic=True,
                    )
                )
            elif msg_type == protocol.TYPE_RADAR:
                frame = protocol.decode_radar(payload)
                radar.append(
                    RadarPacket(
                        ts=frame.ts_ms / 1000.0,
                        presence=frame.presence,
                        fall=frame.fall,
                        motion=frame.motion,
                        synthetic=True,
                    )
                )
        except Exception:  # noqa: BLE001 - skip a malformed frame, keep going
            continue

    return csi, radar


class ReplaySource:
    """One-shot source: returns every packet, then nothing."""

    synthetic = True
    label = "Wokwi replay"

    def __init__(self, csi: list[CsiPacket], radar: list[RadarPacket]) -> None:
        self._csi = csi
        self._radar = radar
        self._done = False
        self.errors: list[str] = []

    def read(self) -> tuple[list[CsiPacket], list[RadarPacket]]:
        if self._done:
            return [], []
        self._done = True
        return self._csi, self._radar

    def close(self) -> None:
        pass


def replay_lines(
    lines: list[str],
    require_loopback: bool = False,
    quiet: bool = False,
) -> tuple[bool, dict]:
    """Run one captured scenario through the real engine. Returns (ok, info)."""
    parsed = parse_log(lines)
    csi, radar = _packets(parsed.frames)

    info: dict = {
        "csi_frames": len(csi),
        "radar_frames": len(radar),
        "bad_lines": parsed.bad_lines,
        "crc_errors": parsed.crc_errors,
        "bad_lengths": parsed.bad_lengths,
        "events": parsed.events,
        "summary": parsed.summary,
        "confirmed_fall": 0,
        "confirmed_bend": 0,
        "windows": 0,
        "decisions": [],
    }

    if not csi:
        if not quiet:
            print("No CSI frames found. Is the log from simulation/wokwi/sketch.ino?")
        return False, info

    # The engine matches radar by timestamp, so radar at the same instant must
    # be available before the window that ends there is processed.
    csi.sort(key=lambda p: p.ts)
    radar.sort(key=lambda p: p.ts)

    engine = Engine(
        source=ReplaySource(csi, radar),
        use_logger=False,  # synthetic replay must never touch dataset/
        source_mode="simulated",
    )
    decisions = engine.poll()
    info["windows"] = engine.windows
    info["decisions"] = decisions

    t0 = min(packet.ts for packet in csi)
    fall = (parsed.events.get("fall_start", t0 + 25.0), parsed.events.get("fall_end", t0 + 33.0))
    bend = (parsed.events.get("bend_start", t0 + 44.0), parsed.events.get("bend_end", t0 + 49.0))

    confirmed_fall = 0
    confirmed_bend = 0
    for decision in decisions:
        if decision.state is not State.CONFIRMED:
            continue
        if fall[0] <= decision.ts <= fall[1]:
            confirmed_fall += 1
        if bend[0] <= decision.ts <= bend[1]:
            confirmed_bend += 1
    info["confirmed_fall"] = confirmed_fall
    info["confirmed_bend"] = confirmed_bend

    summary = parsed.summary
    count_ok = True
    if summary.get("csi_dump"):
        count_ok &= int(summary["csi_dump"]) == len(csi)
    if summary.get("radar"):
        count_ok &= int(summary["radar"]) == len(radar)

    loop_ok = summary.get("uart_loop") != "no-echo"
    if require_loopback:
        loop_ok &= summary.get("uart_loop") == "ok"
    info["loopback"] = summary.get("uart_loop", "unknown")

    ok = (
        confirmed_fall >= 1
        and confirmed_bend == 0
        and parsed.bad_lines == 0
        and parsed.crc_errors == 0
        and parsed.bad_lengths == 0
        and count_ok
        and loop_ok
    )

    if not quiet:
        print("ShadowSense Wokwi replay")
        print(
            f"  frames: csi={len(csi)} radar={len(radar)} "
            f"bad_lines={parsed.bad_lines} crc_errors={parsed.crc_errors} "
            f"bad_lengths={parsed.bad_lengths}"
        )
        print(f"  windows={engine.windows} packets={engine.packets}")
        if summary:
            print(
                "  summary: "
                + " ".join(f"{k}={v}" for k, v in summary.items())
            )
        print("-" * 78)
        for decision in decisions:
            mark = {
                State.NORMAL: " .",
                State.CANDIDATE: " ?",
                State.CONFIRMED: " !",
                State.UNCERTAIN: " ~",
            }[decision.state]
            latency = (
                f"{decision.latency_s:.1f}s"
                if decision.latency_s is not None
                else "-"
            )
            print(
                f"{decision.ts - t0:6.1f}s {mark} {decision.state.value:<9} "
                f"p={decision.evidence.csi_prob:4.2f} "
                f"radar_fall={int(decision.evidence.radar_fall)} "
                f"lat={latency:<5} {decision.reason}"
            )
        print("-" * 78)
        print(f"confirmed during scripted fall: {confirmed_fall} (expected >= 1)")
        print(f"confirmed during bending      : {confirmed_bend} (expected 0)")
        print(f"UART loopback                 : {info['loopback']}")
        if summary:
            print(
                f"frame count check             : "
                f"{'ok' if count_ok else 'MISMATCH'}"
            )
        print("RESULT:", "PASS" if ok else "FAIL")

    engine.close()
    return ok, info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", type=Path, help="Wokwi serial log file")
    parser.add_argument(
        "--require-loopback",
        action="store_true",
        help="fail if the GPIO5->GPIO4 bench jumper produced no echo",
    )
    args = parser.parse_args(argv)

    if not args.log:
        parser.error("--log is required (or run simulation/wokwi/selfcheck.py)")
    if not args.log.exists():
        print(f"log not found: {args.log}")
        return 2

    lines = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
    ok, _ = replay_lines(lines, require_loopback=args.require_loopback)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
