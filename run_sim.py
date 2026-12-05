"""Headless run: exercises the whole pipeline without Streamlit.

    python run_sim.py                 # one 60 s simulated scenario
    python run_sim.py --seconds 120   # two cycles
    python run_sim.py --accel 4       # faster than real time
    python run_sim.py --no-log        # do not touch dataset/

The simulated scenario contains one real fall and one look-alike (bending).
A correct run reports one CONFIRMED alert for the fall, one UNCERTAIN for the
look-alike, and no CONFIRMED alert during bending.
"""

from __future__ import annotations

import argparse
import time

import config
from software.fusion import State
from software.pipeline import Engine
from software.sources import Simulator


class VirtualClock:
    """Monotonic clock that only moves when the runner says so.

    The simulator normally reads the wall clock, which is right for a live
    dashboard and wrong for a pass/fail gate: on a loaded machine the poll
    interval drifts past CONFIRM_SEC and the same script fails. Advancing time
    by hand makes the run reproducible.
    """

    def __init__(self) -> None:
        self._t = 0.0

    def __call__(self) -> float:
        return self._t

    def advance(self, seconds: float) -> None:
        self._t += seconds


def _print_decision(decision, sim: Simulator) -> None:
    t_rel = decision.ts - sim.t0
    mark = {
        State.NORMAL: " .",
        State.CANDIDATE: " ?",
        State.CONFIRMED: " !",
        State.UNCERTAIN: " ~",
    }[decision.state]
    latency = f"{decision.latency_s:.1f}s" if decision.latency_s is not None else "-"
    print(
        f"{t_rel:6.1f}s {mark} {decision.state.value:<9} "
        f"p={decision.evidence.csi_prob:4.2f} "
        f"radar_fall={int(decision.evidence.radar_fall)} "
        f"lat={latency:<5} {decision.reason}"
    )


def _segments(sim: Simulator) -> list[tuple[str, float, float]]:
    out: list[tuple[str, float, float]] = []
    t = 0.0
    for name, duration in sim.scenario:
        out.append((name, t, t + duration))
        t += duration
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Run ShadowSense on the simulator")
    parser.add_argument("--seconds", type=float, default=0.0, help="0 = one scenario cycle")
    parser.add_argument("--accel", type=float, default=1.0, help="speed multiplier")
    parser.add_argument("--no-log", action="store_true", help="skip CSV logging")
    parser.add_argument(
        "--deterministic",
        action="store_true",
        help="advance simulated time in fixed steps instead of the wall clock "
        "(same packets every run; used by tools/verify.py)",
    )
    args = parser.parse_args()

    clock = VirtualClock() if args.deterministic else None
    sim = Simulator(acceleration=args.accel, clock=clock)
    engine = Engine(source=sim, use_logger=not args.no_log)
    duration = args.seconds or sim.total
    segments = _segments(sim)

    print(f"ShadowSense: {duration:.0f} s simulated at {args.accel}x")
    print(f"detector: {engine.detector.kind}")
    print("-" * 66)

    decisions = []

    def handle(found) -> None:
        for decision in found:
            decisions.append(decision)
            _print_decision(decision, sim)

    if clock is not None:
        # 0.05 s of simulated time per poll: forty times finer than
        # CONFIRM_SEC, so the fusion state machine sees every window boundary
        # regardless of how busy the machine is.
        step = 0.05
        for _ in range(max(1, int(round(duration / step)))):
            clock.advance(step / args.accel)
            handle(engine.poll())
    else:
        started = time.monotonic()
        try:
            while (time.monotonic() - started) * args.accel < duration:
                handle(engine.poll())
                time.sleep(0.1)
        except KeyboardInterrupt:
            print("\ninterrupted")

    snap = engine.snapshot()
    print("-" * 66)
    print(
        f"packets={snap['packets']} windows={snap['windows']} "
        f"confirmed={snap['confirmed']} uncertain={snap['uncertain']}"
    )

    falls = [s for s in segments if s[0] == "fall"]
    bends = [s for s in segments if s[0] == "bend"]
    cycles = max(1, int(round(duration / sim.total)))

    def in_window(t_rel: float, span: tuple[str, float, float], cycle: int) -> bool:
        offset = cycle * sim.total
        return span[1] + offset <= t_rel <= span[2] + offset

    confirmed_fall = 0
    confirmed_bend = 0
    for decision in decisions:
        if decision.state is not State.CONFIRMED:
            continue
        t_rel = decision.ts - sim.t0
        for cycle in range(cycles):
            if falls and any(in_window(t_rel, f, cycle) for f in falls):
                confirmed_fall += 1
            if bends and any(in_window(t_rel, b, cycle) for b in bends):
                confirmed_bend += 1

    expected = cycles * (1 if falls else 0)
    print(f"confirmed alerts during scripted falls: {confirmed_fall} (expected {expected})")
    print(f"confirmed alerts during bending      : {confirmed_bend} (expected 0)")
    ok = confirmed_fall >= expected and confirmed_bend == 0
    print("RESULT:", "PASS" if ok else "FAIL")
    if not args.no_log and engine.logger.enabled:
        print(f"windows -> {engine.logger.windows_path}")
        print(f"events  -> {engine.logger.events_path}")
    engine.close()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
