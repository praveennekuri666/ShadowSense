"""Start the live monitor so a phone, tablet or another laptop can watch it.

    python tools/share_monitor.py                    # laptop + same-Wi-Fi devices
    python tools/share_monitor.py --tunnel auto      # + public HTTPS link (first option that actually answers)
    python tools/share_monitor.py --tunnel ssh       # no install, no account: built-in OpenSSH + free relay
    python tools/share_monitor.py --tunnel cloudflared
    python tools/share_monitor.py --port 8502 --no-browser

Same laptop  ->  http://localhost:8501                (full controls)
Same Wi-Fi   ->  http://<laptop-ip>:8501              (read-only live view)
Anywhere     ->  https://<public-host>                (read-only, while this window is open)

A public link only counts once it answers the monitor's health check, so a
relay that is down falls through to the next one. With --tunnel auto the
order is cloudflared, ngrok, tailscale, ssh.

The monitor runs on THIS laptop, next to the ESP32. Closing this window,
letting the laptop sleep, or unplugging the board ends the live view for every
device. Nothing is uploaded to a cloud service; a tunnel is only a temporary
front door to this machine.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from software import remote  # noqa: E402

STREAMLIT_APP = ROOT / "dashboard" / "monitor.py"


# --------------------------------------------------------------------------
# Testable pieces
# --------------------------------------------------------------------------
def port_free(port: int, host: str = "0.0.0.0") -> bool:
    """True when nothing is listening on ``host:port`` yet."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def wait_for_server(port: int, timeout: float = 45.0) -> bool:
    """Wait until Streamlit's health endpoint answers ``ok``."""
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/_stcore/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as response:
                if response.read().strip() == b"ok":
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.4)
    return False


def choose_tunnel(requested: str, available: dict[str, str | None] | None = None) -> tuple[str | None, str | None]:
    """Pick the tunnel tool to use. Returns (kind or None, reason when none)."""
    available = available if available is not None else remote.find_tunnels()
    if requested == "none":
        return None, None
    if requested == "auto":
        for name in remote.TUNNELS:
            if available.get(name):
                return name, None
        return None, f"no tunnel tool found (looked for {', '.join(remote.TUNNELS)})"
    if not available.get(requested):
        return None, f"{requested} is not available - {remote.TUNNEL_HELP[requested]}"
    return requested, None


def public_reachable(url: str, timeout: float = 14.0) -> bool:
    """True once the public link answers the monitor's health check with ``ok``.

    A tunnel can print a URL long before that hostname works (or when its DNS
    is broken, as Cloudflare quick tunnels were in December 2026). Trust the
    answer, not the banner.
    """
    deadline = time.monotonic() + timeout
    health = url.rstrip("/") + "/_stcore/health"
    while True:
        try:
            with urllib.request.urlopen(health, timeout=6) as response:
                if response.status == 200 and response.read().strip() == b"ok":
                    return True
        except (urllib.error.URLError, OSError, ValueError):
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(1.0, remaining))


def banner_lines(urls: dict[str, str | None], port: int, tunnel_note: str | None = None) -> list[str]:
    """The lines printed before the monitor starts."""
    lines = ["", "ShadowSense live monitor - for this laptop, your phone and other laptops", ""]
    lines.append(f"  On this laptop (full controls)     {urls['local']}")
    if urls.get("lan"):
        lines.append(f"  Same Wi-Fi, read-only live view    {urls['lan']}")
    else:
        lines.append("  Same Wi-Fi                         no network address found - join Wi-Fi first")
    if tunnel_note:
        lines.append("")
        lines.append(f"  Anywhere (mobile data)            {tunnel_note}")
        if tunnel_note.startswith("no tunnel tool"):
            lines.append("    Easiest fix: winget install --id Cloudflare.cloudflared")
            lines.append("    then run this command again - no account is needed for a quick tunnel.")
    if urls.get("lan"):
        lines.append("")
        lines.append("  Phone can't connect? Say yes if Windows asks to allow Python on private")
        lines.append("  networks. Manual rule (admin terminal):")
        lines.append(
            "    netsh advfirewall firewall add rule name=\"ShadowSense monitor\" "
            f"dir=in action=allow protocol=TCP localport={port} profile=private"
        )
    lines.append("")
    lines.append("  Keep this window open | laptop plugged in and awake | ESP32 plugged in.")
    return lines


def qr_lines(text: str) -> list[str] | None:
    """Terminal QR code when the optional `qrcode` package is installed."""
    try:
        import qrcode  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - purely decorative
        return None
    qr = qrcode.QRCode(border=1)
    qr.add_data(text)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    lines: list[str] = []
    for row in range(0, len(matrix), 2):
        top = matrix[row]
        bottom = matrix[row + 1] if row + 1 < len(matrix) else [False] * len(top)
        lines.append(
            "".join("█" if t and b else ("▀" if t else ("▄" if b else " ")) for t, b in zip(top, bottom))
        )
    return lines


# --------------------------------------------------------------------------
# Tunnel processes
# --------------------------------------------------------------------------
def _pump_lines(proc, kind: str, found: dict, done: threading.Event, tail: deque) -> None:
    url = None
    try:
        for raw in proc.stdout:  # type: ignore[union-attr]
            line = raw.rstrip()
            tail.append(line)
            if url is None:
                url = remote.parse_tunnel_url(kind, line)
                if url:
                    found["url"] = url
                    done.set()
    except Exception:  # noqa: BLE001 - a closed pipe is not interesting
        pass
    finally:
        done.set()


def start_url_tunnel(argv: list[str], kind: str, timeout: float = 35.0) -> tuple[str | None, subprocess.Popen | None, list[str]]:
    """Start cloudflared, ngrok or an ssh relay and wait for the public URL in its output."""
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        return None, None, [str(exc)]
    found: dict[str, str | None] = {"url": None}
    done = threading.Event()
    tail: deque[str] = deque(maxlen=12)
    threading.Thread(target=_pump_lines, args=(proc, kind, found, done, tail), daemon=True).start()
    done.wait(timeout)
    return found["url"], proc, list(tail)


def start_tailscale(port: int, timeout: float = 45.0) -> tuple[str | None, str]:
    """Expose localhost:port with Tailscale Funnel and return its HTTPS URL."""
    try:
        result = subprocess.run(
            remote.tunnel_argv("tailscale", port), text=True, capture_output=True, timeout=timeout
        )
        output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
        url = remote.parse_tunnel_url("tailscale", output)
        if url is None and result.returncode == 0:
            status = subprocess.run(
                ["tailscale", "status", "--json"], text=True, capture_output=True, timeout=20
            )
            url = remote.tailscale_url_from_status(status.stdout or "")
        return url, output
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)


def _terminate(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    # Line buffering so the links appear at once even when the output is piped
    # to a log file instead of a console window.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:  # noqa: BLE001 - plain stdout objects work as they are
        pass
    parser = argparse.ArgumentParser(description="Run the ShadowSense live monitor so phones and other laptops can watch it.")
    parser.add_argument("--port", type=int, default=8501, help="port to listen on (default 8501)")
    parser.add_argument(
        "--tunnel",
        choices=["auto", "none", "cloudflared", "ngrok", "tailscale", "ssh"],
        default="auto",
        help="public HTTPS link in front of localhost: auto (first option that actually answers), "
        "ssh (no install, no account: built-in OpenSSH + free relay), cloudflared, ngrok, "
        "tailscale, or none (same Wi-Fi only)",
    )
    parser.add_argument("--no-browser", action="store_true", help="do not open the control page on this laptop")
    args = parser.parse_args(argv)

    if not port_free(args.port):
        print(f"\nPort {args.port} is already in use - the monitor may already be running.")
        print(f"  Open it:   http://localhost:{args.port}")
        print("  Or pick another port:  python tools/share_monitor.py --port 8502")
        return 2

    urls = remote.access_urls(args.port)
    available = remote.find_tunnels()
    tunnel_kind, tunnel_note = choose_tunnel(args.tunnel, available)

    for line in banner_lines(urls, args.port, tunnel_note):
        print(line)
    print()

    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(STREAMLIT_APP),
        "--server.address",
        "0.0.0.0",
        "--server.port",
        str(args.port),
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
    ]
    server: subprocess.Popen | None = None
    tunnel_proc: subprocess.Popen | None = None
    try:
        server = subprocess.Popen(command, cwd=str(ROOT))
        if not wait_for_server(args.port):
            print("The monitor did not start in time. Close any other monitor window and try again.")
            return 1
        print(f"  Monitor is up on port {args.port}.")
        if not args.no_browser:
            try:
                webbrowser.open(urls["local"])
            except Exception:  # noqa: BLE001 - no desktop browser is fine
                pass

        candidates = (
            [name for name in remote.TUNNELS if available.get(name)]
            if args.tunnel == "auto"
            else ([tunnel_kind] if tunnel_kind else [])
        )
        if candidates:
            print(f"\n  Trying a public link with: {', '.join(candidates)} ...")
            failures: list[str] = []
            live_url: str | None = None
            live_kind = ""
            for kind in candidates:
                providers: tuple[str | None, ...] = remote.SSH_PROVIDERS if kind == "ssh" else (None,)
                for provider in providers:
                    label = f"ssh ({provider})" if provider else kind
                    print(f"    {label} ...", flush=True)
                    if kind == "tailscale":
                        url, output = start_tailscale(args.port)
                    else:
                        argv = (
                            remote.ssh_argv(args.port, provider or remote.SSH_PROVIDERS[0])
                            if kind == "ssh"
                            else remote.tunnel_argv(kind, args.port)
                        )
                        url, tunnel_proc, tail = start_url_tunnel(
                            argv, kind, timeout=25.0 if kind == "ssh" else 35.0
                        )
                        output = "\n".join(tail)
                    if url:
                        print(f"      link: {url} - waiting until it answers ...", flush=True)
                        if public_reachable(url, timeout=14.0):
                            live_url, live_kind = url, kind
                            break
                        failures.append(f"{label}: the link printed but did not answer (relay or DNS problem)")
                        print("      no answer - trying the next option", flush=True)
                    else:
                        detail = " ".join(output.strip().splitlines()[-2:])
                        failures.append(f"{label}: no link" + (f" ({detail})" if detail else ""))
                        print("      no link", flush=True)
                    _terminate(tunnel_proc)
                    tunnel_proc = None
                if live_url:
                    break

            if live_url:
                print("\n" + "=" * 64)
                print(f"  ANYWHERE (read-only, works on mobile data):  {live_url}")
                print("  Anyone with this link can watch the live view. Controls stay on this laptop.")
                if live_kind == "tailscale":
                    print("  Tailscale keeps this link up in the background after this window closes.")
                    print("  Turn it off with:  tailscale funnel reset")
                elif live_kind == "ssh":
                    print("  Free SSH relay: the link exists only while this window stays open, and a")
                    print("  free relay address can slow down or rotate - restart to get a fresh one.")
                else:
                    print("  The link exists only while this window stays open.")
                qr = qr_lines(live_url)
                if qr:
                    print()
                    for line in qr:
                        print("  " + line)
                print("=" * 64)
            else:
                print("\n  Could not get a working public link.")
                for failure in failures:
                    print("    - " + failure)
                if args.tunnel != "auto" and args.tunnel in remote.TUNNEL_HELP:
                    print("  Hint: " + remote.TUNNEL_HELP[args.tunnel])
                print("  The same-Wi-Fi links above still work. Press Ctrl+C to stop.")
                tunnel_proc = None

        server.wait()
    except KeyboardInterrupt:
        print("\nStopping the monitor and any tunnel ...")
    finally:
        _terminate(tunnel_proc)
        _terminate(server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
