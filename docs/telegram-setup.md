# Telegram and Windows alerts

The host alert stack has three channels; none of them needs the optional
receiver board B red LED / active buzzer on GPIO 6 (`docs/wiring.md`, "Alerts"):

| Channel | Where it runs | Needs |
|---|---|---|
| Laptop chime | dashboard process | nothing |
| Windows toast | dashboard or CLI | Windows 10/11 |
| Telegram | dashboard or CLI | a bot token and a numeric chat ID |

A phone number is **not** a Telegram chat ID, and the Bot API cannot look a
person up by phone number. A bot also cannot start a conversation: the person
must message the bot first. That is a Telegram rule, not a limitation of this
code.

## 1. Create the bot (once, in the Telegram app)

This step cannot be automated from this repository. It needs your Telegram
account.

1. Open Telegram and search for **@BotFather** (the verified account).
2. Send `/newbot`.
3. Give it a display name, then a username ending in `bot`
   (for example `shadowsense_prave_bot`).
4. BotFather replies with a token like `123456789:AAH...`. Treat it as a
   password: anyone with it can send messages as the bot.
5. Open your new bot's chat and press **Start**, then send any message
   (for example `hello`). Without this, Telegram will answer `chat not found`.

## 2. Put the credentials in the environment

Do **not** paste the token into a source file, the README or a screenshot. The
code only reads environment variables.

In PowerShell (current user, survives a reboot):

```powershell
setx SHADOWSENSE_TELEGRAM_TOKEN "123456789:AAH..."
```

Open a **new** terminal after `setx`; existing terminals keep the old
environment. Then find the chat ID:

```powershell
cd "C:\Users\prave\Downloads\New folder (4)\ShadowSense"
.\.venv\Scripts\python.exe -m software.notifications --discover
```

You should see your bot and one or more chats:

```
Bot: @shadowsense_prave_bot (id 123456789)
  chat_id 555000111      private    Praveen
```

Copy the numeric `chat_id` (it can be negative for a group), then:

```powershell
setx SHADOWSENSE_TELEGRAM_CHAT_ID "555000111"
```

**Do not use the number before the colon in the token.** That is the bot's own
ID. Telegram answers `403 Forbidden: the bot can't send messages to the bot`
if you do. Your personal chat ID is a different number, and `--discover` is how
you find it.

Open another new terminal, or start the dashboard from a new one, so both
variables are visible.

## 3. Test the whole path

```powershell
.\.venv\Scripts\python.exe -m software.notifications --status
.\.venv\Scripts\python.exe -m software.notifications --test
```

`--test` plays the chime, shows a toast and sends a message headed
**SHADOWSENSE TEST ALERT** with “No fall detected”. A test never pretends that
someone has fallen. Exit code is non-zero if a configured channel fails.

In the dashboards, the same test is available without a terminal:

* `dashboard/app.py` — sidebar **Test alert**
* `dashboard/monitor.py` — sidebar **Send test alert**

Both show the result per channel. The simulation's scripted falls do **not**
send remote alerts; only a real confirmation from `monitor.py` does.

## Group chats

Add the bot to the group, send one message in the group, then run `--discover`
again. Use the negative `chat_id` it prints. A bot must be allowed to send
messages in the group; check the group's bot permissions if delivery fails.

## What a real alert looks like

`send_possible_fall()` is called once per confirmed event in the live monitor.
The body is fixed by the PRD:

```
SHADOWSENSE ALERT

Possible fall detected.

Time: 2026-11-22 21:14:03
Status: Requires human verification.
Please check on the person.
```

There is no retry loop inside an alert path: a failed Telegram request is
logged and cannot delay the local chime. The confirmation is latched, so one
fall produces one alert. **Acknowledge alert** in the live monitor hides the red
state without resetting the session; a new confirmed event alerts again.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Token check: rejected` | wrong/revoked token | copy it again from BotFather `/mybots` |
| `chat not found` | the bot was never messaged, or the wrong ID | press Start in the bot chat, send a message, run `--discover` |
| `the bot can't send messages to the bot` | you used the bot's own ID (the number before `:`) as the chat ID | run `--discover` and use your personal `chat_id` |
| `403 Forbidden: bot was blocked` | the user blocked the bot | unblock it in Telegram |
| `--discover` prints nothing | no message since the bot was created, or updates were already consumed | send a fresh message, then retry |
| Telegram works, toast does not | Windows notifications disabled for PowerShell | Settings → System → Notifications, allow notifications |
| Alert works but is silent | speakers muted, or **Audible alert** is off | check the sidebar toggle and system volume |

The Windows toast uses the PowerShell WinRT API and an app ID of
`ShadowSense`; it needs no install and no admin rights. It was verified on the
development machine on 2026-11-23. Telegram delivery is not verified until a
real token and chat ID are supplied.

## Rotating or removing the token

In BotFather: `/mybots` → your bot → **API Token** → **Revoke current token**.
Update the environment variable, restart the dashboard, and run `--test` again.
To remove Telegram entirely, delete both `SHADOWSENSE_TELEGRAM_*` variables;
the local chime and toast keep working.
