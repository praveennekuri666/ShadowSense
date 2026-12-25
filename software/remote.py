"""Reach the live monitor from a phone, another laptop, or a tunnel.

The monitor runs on the laptop that has the ESP32 plugged in. This module holds
the small, testable pieces that let other devices watch it:

* ``is_operator`` -- only a request addressed to localhost gets the controls
  (source, fusion tuning, recording, alert tests). Every other address -- the
  laptop's LAN IP, a tunnel hostname, anything behind a proxy -- gets the
  read-only live view.
* ``lan_ip`` / ``access_urls`` -- the addresses to type into a phone that is on
  the same Wi-Fi.
* ``tunnel_argv`` / ``parse_tunnel_url`` -- the public HTTPS URL printed by
  cloudflared, ngrok or Tailscale Funnel.
* ``ssh_argv`` -- the same thing through the OpenSSH client every Windows
  machine already has, relayed by serveo.net or localhost.run. No install, no
  account: useful on a locked-down laptop, or when a tunnel service is down.
  The relay forwards to ``127.0.0.1`` (not ``localhost``) so it reaches
  Streamlit, which listens on IPv4; Windows may resolve ``localhost`` to
  ``::1`` first and return 502. serveo is tried first: in a real browser
  localhost.run's free tier loaded Streamlit's shell but never its live view.

A tunnel URL is a temporary front door to this laptop, not a cloud service:
the laptop must stay on, the monitor must stay running and the ESP32 must stay
plugged in for anyone to see anything.
"""

from __future__ import annotations

import ipaddress
import json
import re
import shutil
import socket
from collections.abc import Mapping

# "0.0.0.0" is what a browser shows when Streamlit is bound to all interfaces
# and opened on the machine itself; it is still this laptop.
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

# A local browser never sends these; a tunnel or reverse proxy does. If one is
# present the request did not come from the laptop itself, even if a proxy
# rewrote the Host header to localhost.
FORWARD_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-host",
    "cf-connecting-ip",
    "cf-ray",
    "true-client-ip",
    "ngrok-trace-id",
    "tailscale-user-login",
)

# In the order `--tunnel auto` tries them.
TUNNELS = ("cloudflared", "ngrok", "tailscale", "ssh")

# Relays tried for the `ssh` tunnel, in order. serveo first: its free tunnel
# served the full live view in a real browser, while localhost.run's loaded
# only Streamlit's blank shell (its health check still answered ok).
SSH_PROVIDERS = ("serveo", "localhost.run")

TUNNEL_HELP = {
    "cloudflared": "winget install --id Cloudflare.cloudflared  (free; a quick tunnel needs no account)",
    "ngrok": "winget install --id ngrok.ngrok  (needs a free authtoken: ngrok config add-authtoken <token>)",
    "tailscale": "winget install --id Tailscale.Tailscale  (needs HTTPS + Funnel enabled in your tailnet)",
    "ssh": "uses the built-in OpenSSH client (no install, no account): relays through "
    "serveo.net, then localhost.run. The free address is temporary and may slow down or rotate.",
}

_PATTERNS = {
    "cloudflared": re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.I),
    "ngrok": re.compile(r"https://[a-z0-9-]+\.ngrok(?:-free)?\.(?:app|dev|io)", re.I),
    "tailscale": re.compile(r"https://[a-z0-9.-]+\.ts\.net", re.I),
    # localhost.run (xxxx.app.lhr.life) and serveo (xxxx.serveousercontent.com).
    # The patterns exclude the providers' own help/console pages.
    "ssh": re.compile(
        r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:lhr\.life|serveousercontent\.com)", re.I
    ),
}


def hostname_of(host_header: str | None) -> str:
    """Host header -> lowercase hostname, with port and IPv6 brackets removed."""
    host = (host_header or "").strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host


def _header(headers: Mapping | None, name: str) -> str | None:
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except Exception:  # noqa: BLE001 - exotic header containers are not worth a crash
        value = None
    if value is not None:
        return str(value)
    try:
        items = headers.items()
    except Exception:  # noqa: BLE001
        return None
    for key, val in items:
        if str(key).lower() == name.lower():
            return str(val)
    return None


def is_operator(headers: Mapping | None) -> bool:
    """True only when the page was opened on the laptop running the monitor.

    No headers (plain script tests, ``AppTest``) counts as local so the tests
    keep exercising the full dashboard. A phone on the same Wi-Fi has the
    laptop's LAN IP as its Host header, and a tunnel has its public hostname,
    so both get the read-only view.
    """
    if headers is None:
        return True
    for name in FORWARD_HEADERS:
        if _header(headers, name):
            return False
    host = hostname_of(_header(headers, "host") or _header(headers, ":authority"))
    if not host:
        return True
    return host in LOOPBACK_HOSTS


def lan_ip() -> str | None:
    """Best-effort LAN IPv4 address of this machine, or None when offline."""
    ip: str | None = None
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # A UDP connect sends nothing; it only asks the OS which interface
        # would be used to reach the outside world.
        probe.connect(("192.0.2.1", 9))  # TEST-NET-1, never routed
        ip = probe.getsockname()[0]
    except OSError:
        ip = None
    finally:
        probe.close()
    if not ip:
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            return None
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if addr.version != 4 or addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        return None
    return str(addr)


def access_urls(port: int, host_ip: str | None = None) -> dict[str, str | None]:
    """The two addresses printed at start-up: laptop (operator) and LAN (viewer)."""
    ip = host_ip if host_ip is not None else lan_ip()
    return {
        "local": f"http://localhost:{port}",
        "lan": f"http://{ip}:{port}" if ip else None,
    }


def find_tunnels() -> dict[str, str | None]:
    """Which tunnel tools are on PATH, by name (``ssh`` is built into Windows)."""
    return {name: shutil.which(name) for name in TUNNELS}


def tunnel_argv(kind: str, port: int) -> list[str]:
    """Command that opens a public HTTPS URL in front of localhost:port."""
    if kind == "cloudflared":
        return ["cloudflared", "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate"]
    if kind == "ngrok":
        return ["ngrok", "http", str(port), "--log", "stdout", "--log-format", "logfmt"]
    if kind == "tailscale":
        return ["tailscale", "funnel", "--bg", str(port)]
    raise ValueError(f"unknown tunnel kind: {kind!r}")


def ssh_argv(port: int, provider: str = "serveo") -> list[str]:
    """OpenSSH command that relays a public HTTPS address to 127.0.0.1:port."""
    # No BatchMode: serveo's free relay authenticates with keyboard-interactive
    # (an empty prompt) and refuses the session without it. Stdin is closed by
    # the caller, so a relay that really wants a password fails instead of hanging.
    common = [
        "ssh",
        "-T",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "ExitOnForwardFailure=yes",
    ]
    forward = f"80:127.0.0.1:{port}"
    if provider == "localhost.run":
        return [*common, "-R", forward, "nokey@localhost.run"]
    if provider == "serveo":
        return [*common, "-R", forward, "serveo.net"]
    raise ValueError(f"unknown ssh tunnel provider: {provider!r}")


def parse_tunnel_url(kind: str, text: str) -> str | None:
    """Pull the public HTTPS URL out of a tunnel tool's output, if present."""
    pattern = _PATTERNS.get(kind)
    if pattern is None:
        raise ValueError(f"unknown tunnel kind: {kind!r}")
    match = pattern.search(text or "")
    return match.group(0).lower() if match else None


def tailscale_url_from_status(status_json: str) -> str | None:
    """Funnel URL from ``tailscale status --json`` (Tailscale prints no URL in --bg mode)."""
    try:
        data = json.loads(status_json)
    except (TypeError, ValueError):
        return None
    name = str(((data or {}).get("Self") or {}).get("DNSName") or "").rstrip(".")
    if not name:
        return None
    return f"https://{name}"
