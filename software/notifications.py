"""Alert channels required by PRD section 15.

Two things this module refuses to do:

* It never raises. A failed Telegram request must not stop the local chime,
  and a broken Windows toast must not stop anything either.
* It never reads credentials from source code. The Telegram bot token and chat
  ID come from the environment (`SHADOWSENSE_TELEGRAM_TOKEN`,
  `SHADOWSENSE_TELEGRAM_CHAT_ID`) and are absent on a fresh checkout.

Both channels are best effort and report success as a boolean. The caller logs
failures; the caller does not retry inside an alert path.

Setup and diagnostics, without putting a token on the command line:

    python -m software.notifications --status
    python -m software.notifications --discover
    python -m software.notifications --test
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import os
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

log = logging.getLogger(__name__)

TELEGRAM_TIMEOUT_S = 8.0
WINDOWS_TIMEOUT_S = 8.0

TOKEN_ENV = "SHADOWSENSE_TELEGRAM_TOKEN"
CHAT_ENV = "SHADOWSENSE_TELEGRAM_CHAT_ID"


def format_message(timestamp: str, status: str = "Requires human verification.") -> str:
    """The exact Telegram body the PRD specifies."""
    return (
        "SHADOWSENSE ALERT\n"
        "\n"
        "Possible fall detected.\n"
        "\n"
        f"Time: {timestamp}\n"
        f"Status: {status}\n"
        "Please check on the person."
    )


def format_test_message(timestamp: str) -> str:
    """A test must be unmistakable: it never claims a person has fallen."""
    return (
        "SHADOWSENSE TEST ALERT\n"
        "\n"
        "No fall detected. This is a channel test.\n"
        "\n"
        f"Time: {timestamp}\n"
        "Status: Test only. No action needed.\n"
        "If you received this, the Telegram alert path works."
    )


def telegram_credentials() -> tuple[str, str] | None:
    token = os.environ.get(TOKEN_ENV, "").strip()
    chat = os.environ.get(CHAT_ENV, "").strip()
    if token and chat:
        return token, chat
    log.info("Telegram not configured: set %s and %s.", TOKEN_ENV, CHAT_ENV)
    return None


def telegram_configured() -> bool:
    """True when both environment variables are present."""
    return bool(os.environ.get(TOKEN_ENV, "").strip() and os.environ.get(CHAT_ENV, "").strip())


def mask_token(token: str) -> str:
    """Enough to recognise a token, never enough to use one."""
    if len(token) <= 10:
        return "*" * len(token)
    return f"{token[:6]}...{token[-4:]}"


def _telegram_request(method: str, token: str, params: dict[str, Any] | None = None) -> Any:
    """One Bot API call. Returns `result`, or None on any failure."""
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = None
    if params is not None:
        data = urllib.parse.urlencode(params).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=TELEGRAM_TIMEOUT_S) as response:
            raw = response.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        if not parsed.get("ok"):
            log.warning("Telegram %s failed: %s", method, parsed.get("description", "no description"))
            return None
        return parsed.get("result")
    except urllib.error.HTTPError as exc:
        # Telegram puts the useful reason in the body: "bot was blocked",
        # "chat not found", "bot can't initiate conversation with a user".
        detail = ""
        try:
            body = json.loads(exc.read().decode("utf-8", errors="replace"))
            detail = str(body.get("description", ""))
        except Exception:  # noqa: BLE001 - the status line is enough
            detail = str(exc.reason)
        detail = detail.replace(token, "<token>")
        log.warning("Telegram %s failed: HTTP %s %s", method, exc.code, detail)
        return None
    except Exception as exc:  # noqa: BLE001 - notification failure must be survivable
        # Never let a token appear in a log line; some HTTP errors include URL.
        detail = str(exc).replace(token, "<token>")
        log.warning("Telegram %s failed: %s", method, detail)
        return None


def send_telegram(text: str) -> bool:
    """POST one message. False on any failure; never raises."""
    credentials = telegram_credentials()
    if credentials is None:
        return False

    token, chat_id = credentials
    result = _telegram_request(
        "sendMessage",
        token,
        {"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"},
    )
    return result is not None


def send_windows_toast(title: str, text: str) -> bool:
    """Show a Windows toast. False on non-Windows or any failure."""
    if platform.system() != "Windows":
        return False

    document = (
        "<toast>"
        "<visual>"
        '<binding template="ToastText02">'
        f"<text id=\"1\">{html.escape(title)}</text>"
        f"<text id=\"2\">{html.escape(text)}</text>"
        "</binding>"
        "</visual>"
        "</toast>"
    )
    script = (
        "$ErrorActionPreference='Stop'\n"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, "
        "ContentType=WindowsRuntime] | Out-Null\n"
        "[Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, "
        "ContentType=WindowsRuntime] | Out-Null\n"
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType=WindowsRuntime] | Out-Null\n"
        f"$xml='{document}'\n"
        "$doc = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        "$doc.LoadXml($xml)\n"
        "$manager = [Windows.UI.Notifications.ToastNotificationManager]"
        "::CreateToastNotifier('ShadowSense')\n"
        "$toast = New-Object Windows.UI.Notifications.ToastNotification $doc\n"
        "$manager.Show($toast)\n"
    )

    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                script,
            ],
            capture_output=True,
            timeout=WINDOWS_TIMEOUT_S,
        )
        if result.returncode != 0:
            log.warning("Windows toast failed: %s", result.stderr.decode("utf-8", "replace")[:300])
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("Windows toast failed: %s", exc)
        return False


def send_possible_fall(
    timestamp: str, *, windows: bool = True, telegram: bool = True
) -> dict[str, bool]:
    """Raise every configured channel. Returns which ones reported success."""
    message = format_message(timestamp)
    sent: dict[str, bool] = {}
    if windows:
        sent["windows"] = send_windows_toast("ShadowSense alert", message)
    if telegram:
        sent["telegram"] = send_telegram(message)
    if not all(sent.values()):
        log.warning("Notification partial failure for %s: %s", timestamp, sent)
    return sent


def send_test_alert(
    timestamp: str | None = None,
    *,
    windows: bool = True,
    telegram: bool = True,
    chime: bool = False,
) -> dict[str, bool]:
    """Exercise the alert path without claiming that anyone has fallen."""
    stamp = timestamp or time.strftime("%Y-%m-%d %H:%M:%S")
    message = format_test_message(stamp)
    sent: dict[str, bool] = {}
    if chime:
        from software.alerts import play_chime

        sent["chime"] = play_chime()
    if windows:
        sent["windows"] = send_windows_toast("ShadowSense test alert", message)
    if telegram:
        sent["telegram"] = send_telegram(message)
    return sent


def discover_chats(token: str | None = None) -> list[dict[str, Any]]:
    """List chats that have messaged the bot, for finding the numeric chat ID.

    Telegram does not allow a bot to look up a user by phone number, and a bot
    cannot start a conversation. The person must message the bot first; then
    `getUpdates` reveals the chat.
    """
    token = (token or os.environ.get(TOKEN_ENV, "")).strip()
    if not token:
        return []
    updates = _telegram_request("getUpdates", token)
    if not isinstance(updates, list):
        return []

    chats: dict[int, dict[str, Any]] = {}
    for update in updates:
        if not isinstance(update, dict):
            continue
        message = update.get("message") or update.get("edited_message")
        if not isinstance(message, dict):
            continue
        chat = message.get("chat")
        if not isinstance(chat, dict) or "id" not in chat:
            continue
        chat_id = int(chat["id"])
        name = (
            chat.get("title")
            or " ".join(part for part in (chat.get("first_name"), chat.get("last_name")) if part)
            or chat.get("username")
            or str(chat_id)
        )
        chats[chat_id] = {"id": chat_id, "name": name, "type": chat.get("type", "unknown")}
    return sorted(chats.values(), key=lambda item: item["id"])


def bot_identity(token: str | None = None) -> dict[str, Any] | None:
    """Return the bot's own `getMe` record when the token is valid."""
    token = (token or os.environ.get(TOKEN_ENV, "")).strip()
    if not token:
        return None
    result = _telegram_request("getMe", token)
    return result if isinstance(result, dict) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check, discover and test the ShadowSense Telegram/Windows alert channels."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true", help="show which channels are configured")
    group.add_argument("--discover", action="store_true", help="list chats that have messaged the bot")
    group.add_argument("--test", action="store_true", help="send a clearly marked test alert")
    args = parser.parse_args(argv)

    token = os.environ.get(TOKEN_ENV, "").strip()
    chat = os.environ.get(CHAT_ENV, "").strip()

    if args.discover:
        if not token:
            print(f"{TOKEN_ENV} is not set.", file=sys.stderr)
            return 2
        identity = bot_identity(token)
        if identity is None:
            print("The token was rejected by Telegram. Check it with @BotFather.", file=sys.stderr)
            return 1
        print(f"Bot: @{identity.get('username', '?')} (id {identity.get('id', '?')})")
        chats = discover_chats(token)
        if not chats:
            print(
                "No chats found. Open Telegram, message the bot (or add it to the group and "
                "send a message), then run --discover again."
            )
            return 1
        for item in chats:
            print(f"  chat_id {item['id']:<16} {item['type']:<10} {item['name']}")
        print(f"\nSet the one you want:  setx {CHAT_ENV} \"<chat_id>\"")
        return 0

    if args.test:
        print(f"Token:  {mask_token(token) if token else 'not set'}")
        print(f"Chat:   {chat or 'not set'}")
        print("Playing chime, showing a toast and sending Telegram where configured...")
        result = send_test_alert(chime=True, windows=True, telegram=telegram_configured())
        for channel, ok in result.items():
            print(f"  {channel:<9} {'ok' if ok else 'failed'}")
        if not telegram_configured():
            print("  telegram  skipped (environment variables not set)")
        # A channel that was not configured is not a failure of this build.
        required = [value for name, value in result.items() if name != "telegram"]
        if telegram_configured():
            required.append(result.get("telegram", False))
        return 0 if all(required) else 1

    # default: status
    identity = bot_identity(token) if token else None
    print(f"Token:  {mask_token(token) if token else 'not set'}")
    print(f"Chat:   {chat or 'not set'}")
    if token and identity is None:
        print("Token check: rejected by Telegram (or no network).")
    elif identity is not None:
        print(f"Token check: ok - @{identity.get('username', '?')}")
    elif token:
        print("Token check: not attempted.")
    print(f"Telegram: {'configured' if telegram_configured() else 'not configured'}")
    print(f"Windows toast: {'available' if platform.system() == 'Windows' else 'not on this OS'}")
    if not telegram_configured():
        print(
            f"\nSet {TOKEN_ENV} and {CHAT_ENV}, then run --discover and --test. "
            "See docs/telegram-setup.md."
        )
    return 0


__all__ = [
    "bot_identity",
    "discover_chats",
    "format_message",
    "format_test_message",
    "mask_token",
    "send_possible_fall",
    "send_telegram",
    "send_test_alert",
    "send_windows_toast",
    "telegram_configured",
    "telegram_credentials",
]


if __name__ == "__main__":
    raise SystemExit(main())
