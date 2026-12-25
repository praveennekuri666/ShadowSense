"""One command that proves the project is not broken.

    python tools/verify.py              # software only
    python tools/verify.py --firmware   # also compile the sketches
    python tools/verify.py --firmware --clean   # after an interrupted compile

Firmware compilation needs `arduino-cli` on PATH (or set ARDUINO_CLI) with the
`esp32:esp32` core and `DFRobot_HumanDetection` installed. Without it the
firmware check is reported as skipped rather than passed -- a skip is honest,
a fake pass is not.

Nothing here touches the hardware or dataset/; it is safe to run before a demo.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
# Sketch -> board family. The ceiling radar node is a normal classic ESP32,
# not the ESP32-S3 used by the CSI and USB radar boards.
SKETCHES = [
    ("firmware/transmitter", "esp32s3"),
    ("firmware/receiver", "esp32s3"),
    ("firmware/receiver_merged", "esp32s3"),
    ("firmware/radar_bridge", "esp32s3"),
    ("firmware/radar_bridge_wifi", "esp32"),
    ("firmware/radar_bridge_bt", "esp32"),
]

# Matches docs/wiring.md: USB-CDC on, 16 MB flash, OPI PSRAM (N16R8 boards).
FQBN = os.environ.get(
    "SHADOWSENSE_FQBN",
    "esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,PSRAM=opi,FlashSize=16M",
)
CLASSIC_FQBN = os.environ.get("SHADOWSENSE_CLASSIC_FQBN", "esp32:esp32:esp32")


def _python() -> str:
    return sys.executable


def _run(cmd: list[str], label: str) -> bool:
    print(f"\n[{label}] {' '.join(cmd)}")
    started = time.time()
    result = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    elapsed = time.time() - started
    output = _ANSI.sub("", (result.stdout or "") + (result.stderr or ""))
    if result.returncode != 0:
        print(output.strip()[-4000:])
        print(f"[{label}] FAILED in {elapsed:.1f}s")
        return False
    tail = [line for line in output.strip().splitlines() if line.strip()][-3:]
    for line in tail:
        print(f"  {line}")
    print(f"[{label}] ok in {elapsed:.1f}s")
    return True


def _find_cli() -> str | None:
    explicit = os.environ.get("ARDUINO_CLI")
    if explicit and Path(explicit).exists():
        return explicit
    return shutil.which("arduino-cli")


def verify_software() -> bool:
    ok = _run([_python(), "-m", "pytest", "tests", "-q"], "tests")
    ok = (
        _run(
            [_python(), "run_sim.py", "--accel", "20", "--no-log", "--deterministic"],
            "simulation",
        )
        and ok
    )
    return ok


def verify_firmware(clean: bool = False) -> bool | None:
    cli = _find_cli()
    if cli is None:
        print("\n[firmware] skipped: arduino-cli not found (set ARDUINO_CLI or add to PATH)")
        return None

    cores = subprocess.run([cli, "core", "list"], text=True, capture_output=True)
    if "esp32:esp32" not in cores.stdout:
        print("\n[firmware] skipped: esp32 core not installed")
        print("  arduino-cli core install esp32:esp32")
        return None

    libs = subprocess.run([cli, "lib", "list"], text=True, capture_output=True)
    if "DFRobot_HumanDetection" not in libs.stdout:
        print("\n[firmware] skipped: DFRobot_HumanDetection library not installed")
        print("  it is not in the Arduino library index; install the release zip:")
        print('  arduino-cli lib install --zip-path DFRobot_HumanDetection.zip')
        return None

    ok = True
    build_dir = Path(os.environ.get("TEMP", ".")) / "shadowsense-build"
    if clean and build_dir.exists():
        # An interrupted compile leaves half-written objects and the next link
        # fails with "file format not recognized" -- which looks like a code bug.
        shutil.rmtree(build_dir, ignore_errors=True)
        print("\n[firmware] build cache cleared")
    for sketch, board in SKETCHES:
        fqbn = CLASSIC_FQBN if board == "esp32" else FQBN
        ok = _run(
            [
                cli,
                "compile",
                "--fqbn",
                fqbn,
                "--build-path",
                str(build_dir / Path(sketch).name),
                sketch,
            ],
            f"firmware:{Path(sketch).name}",
        ) and ok
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ShadowSense end to end")
    parser.add_argument("--firmware", action="store_true", help="also compile the sketches")
    parser.add_argument("--software-only", action="store_true", help="skip the firmware step")
    parser.add_argument(
        "--clean",
        action="store_true",
        help="delete the firmware build cache first (use after an interrupted compile)",
    )
    args = parser.parse_args()

    print(f"project: {ROOT}")
    print(f"python : {_python()}")

    results: dict[str, bool | None] = {}
    results["software"] = verify_software()
    if args.firmware and not args.software_only:
        results["firmware"] = verify_firmware(clean=args.clean)

    print("\n" + "=" * 60)
    for name, value in results.items():
        state = "PASS" if value else ("SKIPPED" if value is None else "FAIL")
        print(f"  {name:<10} {state}")

    if any(value is False for value in results.values()):
        return 1
    if results.get("firmware") is None:
        if args.firmware and not args.software_only:
            print("\nFirmware was not verified. Do not report it as working.")
        else:
            print("\nFirmware not requested (add --firmware to compile the sketches).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
