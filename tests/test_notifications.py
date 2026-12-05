"""Alert channels must fail quietly and keep credentials out of source."""

from __future__ import annotations

import io
import json
import os

import pytest

from software import notifications
from software.notifications import (
    discover_chats,
    format_message,
    format_test_message,
    mask_token,
    send_possible_fall,
    send_telegram,
    send_test_alert,
    telegram_configured,
    telegram_credentials,
)


def test_the_message_matches_the_prd_template():
    message = format_message("2026-11-21 12:00:00")
    assert message.startswith("SHADOWSENSE ALERT")
    assert "Possible fall detected." in message
    assert "Time: 2026-11-21 12:00:00" in message
    assert "Status: Requires human verification." in message
    assert "Please check on the person." in message


def test_no_credentials_is_reported_rather_than_crashing(monkeypatch):
    monkeypatch.delenv("SHADOWSENSE_TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("SHADOWSENSE_TELEGRAM_CHAT_ID", raising=False)
    assert telegram_credentials() is None
    # The caller's local alarm must survive this.
    assert send_telegram("hello") is False
    assert send_possible_fall("now", windows=False) == {"telegram": False}


def test_a_broken_endpoint_does_not_raise(monkeypatch):
    import urllib.request

    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_TOKEN", "not-a-token")
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_CHAT_ID", "0")

    def unreachable(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    assert send_telegram("hello") is False


def test_credentials_are_read_from_the_environment_only(monkeypatch):
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_TOKEN", "token")
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_CHAT_ID", "chat")
    assert telegram_credentials() == ("token", "chat")


def test_source_code_has_no_hardcoded_bot_token():
    path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "software",
        "notifications.py",
    )
    text = open(path, encoding="utf-8").read()
    assert "bot7" not in text.lower()


def test_the_test_message_can_never_be_mistaken_for_a_fall():
    message = format_test_message("2026-11-22 12:00:00")
    assert message.startswith("SHADOWSENSE TEST ALERT")
    assert "No fall detected" in message
    assert "Please check on the person" not in message
    assert "Possible fall detected" not in message


def test_configured_requires_both_values(monkeypatch):
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_TOKEN", "token")
    monkeypatch.delenv("SHADOWSENSE_TELEGRAM_CHAT_ID", raising=False)
    assert telegram_configured() is False
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_CHAT_ID", "chat")
    assert telegram_configured() is True


def test_test_alert_reports_each_requested_channel(monkeypatch):
    monkeypatch.setattr(notifications, "send_windows_toast", lambda *a, **k: True)
    monkeypatch.setattr(notifications, "send_telegram", lambda *a, **k: True)
    assert send_test_alert("now", chime=False) == {"windows": True, "telegram": True}


class _FakeResponse:
    def __init__(self, body: dict):
        self._body = json.dumps(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._body


def test_send_telegram_parses_the_api_reply(monkeypatch):
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_CHAT_ID", "42")

    def ok(*args, **kwargs):
        return _FakeResponse({"ok": True, "result": {"message_id": 1}})

    monkeypatch.setattr(notifications.urllib.request, "urlopen", ok)
    assert send_telegram("hello") is True

    def rejected(*args, **kwargs):
        return _FakeResponse({"ok": False, "description": "chat not found"})

    monkeypatch.setattr(notifications.urllib.request, "urlopen", rejected)
    assert send_telegram("hello") is False


def test_a_failure_never_prints_the_token(monkeypatch, caplog):
    token = "123456789:AAH-secret-value"
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_TOKEN", token)
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(
        notifications.urllib.request,
        "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(OSError(f"failed for {token}")),
    )
    with caplog.at_level("WARNING"):
        assert send_telegram("hello") is False
    assert token not in caplog.text
    assert "<token>" in caplog.text


def test_a_403_body_is_reported_without_the_token(monkeypatch, caplog):
    import urllib.error

    token = "123456789:AAH-secret-value"
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_TOKEN", token)
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_CHAT_ID", "42")
    body = json.dumps(
        {"ok": False, "description": "Forbidden: the bot can't send messages to the bot"}
    ).encode("utf-8")

    def forbidden(request, timeout=0):
        raise urllib.error.HTTPError(
            request.full_url, 403, "Forbidden", {}, io.BytesIO(body)
        )

    monkeypatch.setattr(notifications.urllib.request, "urlopen", forbidden)
    with caplog.at_level("WARNING"):
        assert send_telegram("hello") is False
    # The reason is what makes a 403 actionable; the token must not appear.
    assert "the bot can't send messages to the bot" in caplog.text
    assert token not in caplog.text


def test_discovery_finds_a_chat_from_a_message(monkeypatch):
    monkeypatch.setenv("SHADOWSENSE_TELEGRAM_TOKEN", "123:abc")
    updates = {
        "ok": True,
        "result": [
            {
                "update_id": 1,
                "message": {
                    "chat": {"id": 555000111, "type": "private", "first_name": "Praveen"},
                    "text": "hello",
                },
            },
            {"update_id": 2, "message": {"chat": {"id": -1001, "type": "group", "title": "Home"}}},
            {"update_id": 3},
        ],
    }

    monkeypatch.setattr(
        notifications.urllib.request, "urlopen", lambda *a, **k: _FakeResponse(updates)
    )
    assert discover_chats() == [
        {"id": -1001, "name": "Home", "type": "group"},
        {"id": 555000111, "name": "Praveen", "type": "private"},
    ]


def test_discovery_without_a_token_is_empty(monkeypatch):
    monkeypatch.delenv("SHADOWSENSE_TELEGRAM_TOKEN", raising=False)
    assert discover_chats() == []


def test_tokens_are_masked_for_display():
    assert mask_token("123456789:AAH-secret-value") == "123456...alue"
    assert mask_token("short") == "*****"
    assert "secret" not in mask_token("123456789:AAH-secret-value")
