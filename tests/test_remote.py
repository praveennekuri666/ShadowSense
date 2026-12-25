"""Phone / laptop-anywhere access: who may control the monitor and which URLs to print.

The rule under test is the safety rule: only a request addressed to localhost
gets the controls. A LAN IP, a tunnel hostname, or anything a proxy forwarded
is a read-only viewer.
"""

from __future__ import annotations

import socket

import pytest

from software import remote
from tools import share_monitor


def test_only_localhost_counts_as_the_operator():
    assert remote.is_operator({})
    assert remote.is_operator({"Host": "localhost:8501"})
    assert remote.is_operator({"host": "127.0.0.1:8501"})
    assert remote.is_operator({"Host": "[::1]:8501"})
    assert remote.is_operator({"Host": "0.0.0.0:8501"})
    assert not remote.is_operator({"Host": "192.168.1.23:8501"})
    assert not remote.is_operator({"Host": "my-laptop:8501"})
    assert not remote.is_operator({"Host": "cool-words-1234.trycloudflare.com"})
    assert not remote.is_operator({"Host": "ab12-cd.ngrok-free.app"})
    assert not remote.is_operator({"Host": "pc.tailnet.ts.net"})


def test_forwarded_requests_are_never_operators_even_with_a_localhost_host():
    assert not remote.is_operator({"Host": "localhost:8501", "X-Forwarded-For": "203.0.113.9"})
    assert not remote.is_operator({"Host": "127.0.0.1:8501", "CF-Connecting-IP": "203.0.113.9"})
    assert not remote.is_operator({"Host": "localhost:8501", "X-Forwarded-Host": "x.trycloudflare.com"})


def test_host_header_parsing():
    assert remote.hostname_of("LocalHost:8501") == "localhost"
    assert remote.hostname_of("[::1]:8501") == "::1"
    assert remote.hostname_of("example.com") == "example.com"
    assert remote.hostname_of("") == ""
    assert remote.hostname_of(None) == ""


def test_access_urls():
    urls = remote.access_urls(8501, host_ip="192.168.0.42")
    assert urls == {"local": "http://localhost:8501", "lan": "http://192.168.0.42:8501"}
    offline = remote.access_urls(9000, host_ip="")
    assert offline["local"] == "http://localhost:9000"
    assert offline["lan"] is None
    assert remote.access_urls(9000, host_ip=None)["local"] == "http://localhost:9000"


def test_tunnel_commands_and_url_parsing():
    assert remote.tunnel_argv("cloudflared", 8501)[:2] == ["cloudflared", "tunnel"]
    assert "8501" in remote.tunnel_argv("ngrok", 8501)
    assert remote.tunnel_argv("tailscale", 8501) == ["tailscale", "funnel", "--bg", "8501"]
    with pytest.raises(ValueError):
        remote.tunnel_argv("carrier-pigeon", 8501)

    box = "|  https://brave-tiger-42.trycloudflare.com  |"
    assert remote.parse_tunnel_url("cloudflared", box) == "https://brave-tiger-42.trycloudflare.com"
    assert remote.parse_tunnel_url("cloudflared", "no url here") is None
    assert (
        remote.parse_tunnel_url("ngrok", "t=2026 url=https://ab12-cd.ngrok-free.app addr=1.2.3.4")
        == "https://ab12-cd.ngrok-free.app"
    )
    assert (
        remote.parse_tunnel_url("tailscale", "Available on https://my-pc.tail1234.ts.net/")
        == "https://my-pc.tail1234.ts.net"
    )
    with pytest.raises(ValueError):
        remote.parse_tunnel_url("carrier-pigeon", "https://x")


def test_ssh_relay_needs_no_install_and_forwards_to_ipv4():
    """The no-account fallback: built-in OpenSSH, serveo.net then localhost.run.

    127.0.0.1 and not localhost: Streamlit listens on IPv4, while Windows can
    resolve localhost to ::1 first and the relay answers 502. serveo first
    because localhost.run's free tier loaded a blank Streamlit shell in a real
    browser even though its health check answered.
    """
    assert "ssh" in remote.TUNNELS and remote.TUNNELS[-1] == "ssh"
    assert remote.SSH_PROVIDERS == ("serveo", "localhost.run")
    assert "ssh" in remote.find_tunnels()

    lhr = remote.ssh_argv(8501, "localhost.run")
    assert lhr[:1] == ["ssh"] and "nokey@localhost.run" in lhr
    assert lhr[lhr.index("-R") + 1] == "80:127.0.0.1:8501"
    serveo = remote.ssh_argv(8501, "serveo")
    assert serveo[-1] == "serveo.net" and serveo[serveo.index("-R") + 1] == "80:127.0.0.1:8501"
    for argv in (lhr, serveo):
        assert "ExitOnForwardFailure=yes" in argv and "StrictHostKeyChecking=accept-new" in argv
        assert "BatchMode=yes" not in argv, "serveo needs keyboard-interactive auth"
    with pytest.raises(ValueError):
        remote.ssh_argv(8501, "carrier-pigeon")


def test_ssh_relay_url_parsing_ignores_the_providers_own_pages():
    lhr_line = "034cc5085728f4.app.lhr.life tunneled with tls termination, https://034cc5085728f4.app.lhr.life"
    assert remote.parse_tunnel_url("ssh", lhr_line) == "https://034cc5085728f4.app.lhr.life"
    serveo_line = "Forwarding HTTP traffic from https://c7af86d916865ee0-163-223-49-84.serveousercontent.com"
    assert (
        remote.parse_tunnel_url("ssh", serveo_line)
        == "https://c7af86d916865ee0-163-223-49-84.serveousercontent.com"
    )
    assert remote.parse_tunnel_url("ssh", "To learn more: https://localhost.run/docs/") is None
    assert remote.parse_tunnel_url("ssh", "manage at https://console.serveo.net") is None
    assert remote.parse_tunnel_url("ssh", "no url here") is None


def test_public_link_only_counts_once_it_answers():
    """A printed URL is not a working link: the health check decides."""
    body = {"ok": True}

    class FakeResponse:
        status = 200

        def read(self):
            return b"ok" if body["ok"] else b"not ok"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(url, timeout=None):
        assert url == "https://example.test/_stcore/health"
        if not body["ok"]:
            raise OSError("name not resolved")
        return FakeResponse()

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(share_monitor.urllib.request, "urlopen", fake_urlopen)
        assert share_monitor.public_reachable("https://example.test", timeout=1.0)
        body["ok"] = False
        assert not share_monitor.public_reachable("https://example.test/", timeout=0.3)
    finally:
        monkeypatch.undo()


def test_tailscale_url_from_status():
    status = '{"Self": {"DNSName": "my-pc.tail1234.ts.net."}}'
    assert remote.tailscale_url_from_status(status) == "https://my-pc.tail1234.ts.net"
    assert remote.tailscale_url_from_status("not json") is None
    assert remote.tailscale_url_from_status("{}") is None


def test_choose_tunnel():
    none = {"cloudflared": None, "ngrok": None, "tailscale": None, "ssh": None}
    one = {"cloudflared": "C:/cloudflared.exe", "ngrok": None, "tailscale": None, "ssh": "C:/ssh.exe"}
    only_ssh = {"cloudflared": None, "ngrok": None, "tailscale": None, "ssh": "C:/ssh.exe"}
    assert share_monitor.choose_tunnel("none", one) == (None, None)
    kind, note = share_monitor.choose_tunnel("auto", none)
    assert kind is None and note and "no tunnel tool" in note and "ssh" in note
    assert share_monitor.choose_tunnel("auto", one) == ("cloudflared", None)
    assert share_monitor.choose_tunnel("auto", only_ssh) == ("ssh", None)
    kind, note = share_monitor.choose_tunnel("ngrok", one)
    assert kind is None and note and "ngrok" in note
    assert share_monitor.choose_tunnel("cloudflared", one) == ("cloudflared", None)
    assert share_monitor.choose_tunnel("ssh", one) == ("ssh", None)
    kind, note = share_monitor.choose_tunnel("ssh", none)
    assert kind is None and note and "OpenSSH" in note


def test_banner_shows_laptop_lan_and_firewall_tip():
    lines = share_monitor.banner_lines(
        {"local": "http://localhost:8501", "lan": "http://192.168.0.42:8501"}, 8501
    )
    text = "\n".join(lines)
    assert "http://localhost:8501" in text and "http://192.168.0.42:8501" in text
    assert "localport=8501" in text
    assert "read-only" in text

    offline = "\n".join(
        share_monitor.banner_lines(
            {"local": "http://localhost:8501", "lan": None},
            8501,
            "no tunnel tool found (looked for cloudflared, ngrok, tailscale)",
        )
    )
    assert "no network address" in offline
    assert "Cloudflare.cloudflared" in offline
    assert "localport" not in offline


def test_port_free_tells_a_taken_port_from_a_free_one():
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        holder.bind(("0.0.0.0", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        assert not share_monitor.port_free(port)
    finally:
        holder.close()
    assert share_monitor.port_free(port)
