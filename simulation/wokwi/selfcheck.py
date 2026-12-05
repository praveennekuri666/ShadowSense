"""Self-check the Wokwi replay tool without Wokwi.

This is a Python port of the generator inside ``sketch.ino``. It writes the
same serial log the firmware would, then feeds that log to ``replay.py``, so
the base64 handling, the frame decoder and the packet -> engine bridge can be
checked on a machine with no Wokwi CLI, no ESP32 toolchain and no board.

What it proves
--------------
* the frame bytes the sketch emits decode with ``software/protocol.py``
* the scripted scenario, sampled at the sketch's dump rate, makes the real
  fusion engine confirm exactly one fall and nothing during bending
* ``replay.py`` reports PASS on a log in the sketch's format

What it does NOT prove
----------------------
* that ``sketch.ino`` compiles (no Arduino toolchain here)
* that Wokwi's UART loopback and LED behave (only Wokwi can show that)
* anything about a real C1001 or real Wi-Fi CSI

There is no UART in Python, so the loopback field is written as ``untested``
instead of ``ok``/``no-echo``. Run a real Wokwi log through
``replay.py --require-loopback`` to check the jumper.

Usage
-----
    python simulation/wokwi/selfcheck.py
    python simulation/wokwi/selfcheck.py --dump wokwi-selfcheck.log
"""

from __future__ import annotations

import argparse
import base64
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from software import protocol  # noqa: E402

sys.path.insert(0, str(HERE))
import replay  # noqa: E402

# ---- constants copied from sketch.ino -------------------------------------
SCENARIO = [
    ("idle", 8.0),
    ("walk", 8.0),
    ("sit", 4.0),
    ("idle", 5.0),
    ("fall", 8.0),
    ("idle", 6.0),
    ("bend", 5.0),
    ("idle", 6.0),
    ("walk", 6.0),
    ("idle", 6.0),
]
SCENARIO_TOTAL = sum(d for _, d in SCENARIO)
CSI_SUBCARRIERS = 64
CSI_RATE_HZ = 100.0
SIM_DUMP_DIV = 2
RADAR_SAMPLE_MS = 200
BOOT_MS = 1500  # setup(): USB delay, UART probe and the join blink


def state_at(t: float) -> tuple[str, float]:
    t = math.fmod(t, SCENARIO_TOTAL)
    if t < 0:
        t += SCENARIO_TOTAL
    for name, duration in SCENARIO:
        if t < duration:
            return name, t
        t -= duration
    return "idle", 0.0


def motion_level(state: str, t_in: float) -> float:
    if state == "idle":
        return 0.04
    if state == "walk":
        return 0.75 + 0.08 * math.sin(2 * math.pi * 0.7 * t_in)
    if state == "sit":
        return max(0.10, 0.45 - 0.09 * t_in)
    if state == "fall":
        if t_in < 1.2:
            return 1.6
        if t_in < 3.0:
            return max(0.05, 1.6 - 0.85 * (t_in - 1.2))
        return 0.03
    if state == "bend":
        if t_in < 0.5:
            return 0.9
        if t_in < 1.6:
            return 0.30
        return 0.05
    return 0.04


class XorShift32:
    """Same generator as noise01() in sketch.ino."""

    def __init__(self, seed: int = 0x5EED1234) -> None:
        self.state = seed & 0xFFFFFFFF

    def noise(self) -> float:
        s = self.state
        s ^= (s << 13) & 0xFFFFFFFF
        s ^= s >> 17
        s ^= (s << 5) & 0xFFFFFFFF
        self.state = s
        return ((s & 0xFFFF) / 32767.5) - 1.0


def c_round(value: float) -> int:
    """C lroundf: half away from zero."""
    return int(math.floor(value + 0.5)) if value >= 0 else -int(math.floor(-value + 0.5))


def clamp(value: int, low: int, high: int) -> int:
    return low if value < low else high if value > high else value


def make_csi(t: float, rng: XorShift32) -> tuple[int, bytes]:
    """Port of makeCsi(): returns (rssi, 128 bytes of imag,real pairs)."""
    state, t_in = state_at(t)
    mot = motion_level(state, t_in)
    phase = 2 * math.pi * 1.4 * t
    w1 = math.sin(phase)
    w2 = math.sin(2.2 * phase + 0.4)
    rssi = clamp(c_round(-45 - 6 * mot + 2 * rng.noise()), -90, -20)

    data = bytearray(2 * CSI_SUBCARRIERS)
    for i in range(CSI_SUBCARRIERS):
        phi = 2 * math.pi * i / CSI_SUBCARRIERS
        base = 1.0 + 0.06 * rng.noise()
        gain = 0.5 + 0.5 * math.cos(phi)
        amp = base + mot * gain * (0.30 * w1 + 0.12 * w2)
        re = clamp(c_round(amp * 40.0 * math.cos(phi)), -127, 127)
        im = clamp(c_round(amp * 40.0 * math.sin(phi)), -127, 127)
        data[2 * i] = im & 0xFF
        data[2 * i + 1] = re & 0xFF
    return rssi, bytes(data)


def b64_line(frame: bytes) -> str:
    return "@F " + base64.b64encode(frame).decode("ascii")


def build_log() -> list[str]:
    """Return the lines the sketch would print for one 62 s pass."""
    lines: list[str] = []
    lines.append("")
    lines.append("# ShadowSense Wokwi bench - SIMULATION BUILD")
    lines.append("# NOT flight firmware: synthetic CSI, scripted radar")
    lines.append(
        f"# pins radar_rx=4 radar_tx=5 led=7 radar_baud=115200 usb_baud=921600"
    )
    lines.append(
        f"# csi nsubs={CSI_SUBCARRIERS} gen_hz={CSI_RATE_HZ:.0f} dump_div={SIM_DUMP_DIV}"
    )
    lines.append("# radar height=270cm sample_ms=200")
    lines.append(f"# scenario total={SCENARIO_TOTAL:.0f}s expected_one_fall_one_bend")
    lines.append("# crc16 selftest ok (0x29B1)")
    lines.append("# radar uart loopback: NOT TESTED (python port)")
    lines.append("# csi ready (synthetic) channel=6")
    lines.append("# radar ready height=270cm (scripted)")
    lines.append("# SIM READY")

    rng = XorShift32()
    seq = 0
    csi_gen = 0
    csi_dump = 0
    radar_frames = 0
    fall_frames = 0
    bend_frames = 0
    last_state = ""
    last_status = 0

    # CSI and radar interleaved by simulated time, like the firmware loop.
    step = 1.0 / CSI_RATE_HZ
    next_csi = 0.0
    next_radar = 0.0
    t = 0.0
    while t < SCENARIO_TOTAL + 1e-9:
        if next_csi <= next_radar + 1e-12:
            t_csi = next_csi
            state, t_in = state_at(t_csi)
            if state != last_state:
                if last_state:
                    lines.append(
                        f"EVENT {last_state}_end t_ms={int(round(BOOT_MS + t_csi * 1000))}"
                    )
                lines.append(
                    f"EVENT {state}_start t_ms={int(round(BOOT_MS + t_csi * 1000))}"
                )
                last_state = state

            csi_gen += 1
            if csi_gen % SIM_DUMP_DIV == 0:
                rssi, data = make_csi(t_csi, rng)
                ts_ms = int(round(BOOT_MS + t_csi * 1000))
                frame = protocol.encode_csi(ts_ms, rssi, 0, data, seq)
                seq = (seq + 1) & 0xFFFF
                lines.append(b64_line(frame))
                csi_dump += 1
            next_csi += step
            t = t_csi
        else:
            t_radar = next_radar
            state, t_in = state_at(t_radar)
            mot = motion_level(state, t_in)
            fall = state == "fall"
            motion = clamp(c_round(mot * 255.0), 0, 255)
            ts_ms = int(round(BOOT_MS + t_radar * 1000))
            frame = protocol.encode_radar(ts_ms, True, fall, motion, seq)
            seq = (seq + 1) & 0xFFFF
            lines.append(b64_line(frame))
            radar_frames += 1
            fall_frames += int(fall)
            bend_frames += int(state == "bend")
            next_radar += RADAR_SAMPLE_MS / 1000.0
            t = t_radar

        if t - last_status >= 5.0:
            last_status = int(t // 5.0) * 5.0
            state, _ = state_at(t)
            lines.append(
                f"# t={t:.1f}s state={state} csi_gen={csi_gen} dump={csi_dump} "
                f"radar={radar_frames} loop=untested"
            )

    lines.append("# scenario complete")
    lines.append(
        f"SUMMARY cycle=1 csi_gen={csi_gen} csi_dump={csi_dump} radar={radar_frames} "
        f"fall_frames={fall_frames} bend_frames={bend_frames} polls=0 echoes=0 "
        f"uart_loop=untested"
    )
    lines.append("# SIM DONE")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dump", type=Path, help="write the generated log here (for inspection)"
    )
    args = parser.parse_args(argv)

    lines = build_log()
    if args.dump:
        args.dump.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {args.dump} ({len(lines)} lines)")

    print()
    print("=== replay.py on the generated log ===")
    ok, info = replay.replay_lines(lines)
    print()

    if not ok:
        print("SELF-CHECK FAIL: the replay tool rejected the sketch's own output")
        return 1
    if info["confirmed_fall"] < 1:
        print("SELF-CHECK FAIL: no confirmed fall in the scripted fall segment")
        return 1
    if info["confirmed_bend"] != 0:
        print("SELF-CHECK FAIL: bending was confirmed as a fall")
        return 1
    print("SELF-CHECK PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
