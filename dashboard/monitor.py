"""ShadowSense hardware monitor.

    streamlit run dashboard/monitor.py       # this laptop only
    python tools/share_monitor.py            # + phone / other laptops (same Wi-Fi or a tunnel)

The live view for flashed boards: the simulator or serial sources feed the real
pipeline, and the banner says which one you are looking at. The synthetic
demonstration interface is `dashboard/app.py`.

Whoever opens this page on the laptop that runs the monitor (localhost) gets
the controls. A phone, another laptop, or anyone arriving through a tunnel gets
the same live session, read-only: one engine per server, shared by every screen.
"""

from __future__ import annotations

import threading
import time

import pandas as pd
import streamlit as st

import config
from software import remote
from software.alerts import board_alert_due, chime_due, chime_wav, notify_due
from software.notifications import send_possible_fall, send_test_alert, telegram_configured
from software.pipeline import Engine
from software.sources import UDP_RADAR_PORT, available_ports, udp_radar_address

st.set_page_config(
    page_title="ShadowSense live monitor",
    page_icon="📡",
    layout="wide",
    initial_sidebar_state="auto",
)

STATE_META = {
    "normal": ("Normal", "No unusual event."),
    "candidate": ("Confirming", "Fall signature detected; waiting for the subject to stop moving."),
    "confirmed": ("Fall confirmed", "Both sensors agree and the subject is not moving."),
    "uncertain": ("Check on this", "Sensor disagreement or a fall-like event. Needs a human look."),
}

# Phone polish. Streamlit's own layout already wraps metrics and stacks the
# two chart columns on a narrow screen; these rules only trim the wasted
# vertical space (44 px heading, 96 px top padding) and enlarge tap targets.
MOBILE_CSS = """
<style>
[data-testid="stAppDeployButton"] { display: none !important; }
.ss-remote {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  border: 1px solid #bfdbfe; background: #eff6ff; color: #1e3a8a;
  border-radius: 12px; padding: 9px 14px; margin: 0 0 12px;
  font-size: 0.9rem; line-height: 1.35;
}
.ss-remote .dot {
  width: 9px; height: 9px; border-radius: 50%; background: #22c55e;
  box-shadow: 0 0 0 4px rgba(34, 197, 94, 0.22); flex: none;
}
.ss-remote b { font-weight: 700; }
.ss-remote .what { color: #475569; }
@media (max-width: 760px) {
  [data-testid="stMainBlockContainer"] { padding: 3.4rem 0.9rem 3rem !important; }
  h1 { font-size: 1.8rem !important; line-height: 1.2 !important; }
  [data-testid="stMetric"] { padding: 0.65rem 0.85rem !important; min-height: 0 !important; }
  [data-testid="stMetricValue"] { font-size: 1.55rem !important; }
  [data-testid="stMetricLabel"] p { font-size: 0.84rem !important; }
  [data-testid="stAlert"] p { font-size: 0.95rem !important; }
  [data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-primary"], .stButton > button {
    min-height: 2.75rem;
  }
  [data-testid="stVegaLiteChart"] { max-width: 100%; }
  .ss-remote { font-size: 0.86rem; padding: 8px 12px; }
}
</style>
"""


@st.cache_data(show_spinner=False)
def alert_wav() -> bytes:
    """Cached so the tone is synthesised once, not every 500 ms render."""
    return chime_wav()


@st.cache_resource(show_spinner="Starting engine…")
def _session_slot() -> dict:
    """The one engine of this server process, shared by every open screen.

    The laptop creates and replaces it from the sidebar. Remote viewers never
    create one; they read whatever is in the slot, so switching the source on
    the laptop switches every phone with it.
    """
    return {"key": None, "engine": None, "label": "", "lock": threading.Lock()}


def _make_engine(
    mode: str, csi_port: str, radar_port: str, acceleration: float, session: str
) -> Engine:
    source = None
    if mode == "Hardware":
        from software.sources import SerialSource

        source = SerialSource(
            csi_port=csi_port or None, radar_port=None if radar_port == "none" else radar_port
        )
    return Engine(
        source=source,
        source_mode="live" if mode == "Hardware" else "simulated",
        acceleration=acceleration,
        session=session,
    )


def describe_source(mode: str, csi_port: str, radar_port: str, acceleration: float, session: str) -> str:
    """One line a phone viewer can read: what is actually being monitored."""
    if mode == "Hardware":
        parts = [f"Hardware · CSI {csi_port or '—'}"]
        if radar_port and str(radar_port).lower().startswith("udp"):
            raw = str(radar_port).split(":", 1)[1] if ":" in str(radar_port) else ""
            parts.append(f"radar Wi-Fi UDP {raw or UDP_RADAR_PORT}")
        else:
            parts.append(f"radar {radar_port if radar_port and radar_port != 'none' else 'none'}")
        label = " · ".join(parts)
    else:
        label = f"Simulated data · {acceleration:g}× speed"
    return label + (f" · session {session.strip()}" if session and session.strip() else "")


def get_engine(
    mode: str, csi_port: str, radar_port: str, acceleration: float, session: str
) -> Engine:
    slot = _session_slot()
    key = (mode, csi_port, radar_port, acceleration, session)
    with slot["lock"]:
        if slot["engine"] is not None and slot["key"] == key:
            return slot["engine"]
        engine = _make_engine(mode, csi_port, radar_port, acceleration, session)
        old = slot["engine"]
        slot["engine"] = engine
        slot["key"] = key
        slot["label"] = describe_source(mode, csi_port, radar_port, acceleration, session)
    if old is not None:
        try:
            old.close()
        except Exception:  # noqa: BLE001 - a stale serial port must not block the new engine
            pass
    return engine


def is_operator() -> bool:
    """Controls only on the laptop itself; every other host is a read-only viewer."""
    try:
        headers = st.context.headers
    except Exception:  # noqa: BLE001 - no request context
        return True
    return remote.is_operator(headers)


def operator_sidebar() -> dict:
    with st.sidebar:
        st.subheader("Source", anchor=False)
        mode = st.segmented_control(
            "Input",
            ["Simulated", "Hardware"],
            default="Simulated",
            label_visibility="collapsed",
            key="mode",
        ) or "Simulated"

        csi_port = radar_port = ""
        acceleration = 1.0
        if mode == "Hardware":
            ports = available_ports()
            if not ports:
                st.error("No serial ports found. Plug in the ESP32 and reload.", icon=":material/usb_off:")
            csi_port = st.selectbox("CSI port (ESP32 receiver)", ports or ["—"])
            udp_radar = udp_radar_address()
            radar_port = st.selectbox(
                "Radar port",
                ["none", udp_radar, *(ports or [])],
                format_func=lambda value: (
                    f"Wi-Fi radar (UDP {UDP_RADAR_PORT})" if value == udp_radar else value
                ),
                help="Option H: pick the outgoing Bluetooth COM port paired to the ceiling "
                "ESP32 (e.g. COM6). Pick 'Wi-Fi radar' for Option C over UDP; pick 'none' "
                "when board B relays radar on the CSI cable (Option B) or runs CSI only.",
            )
        else:
            acceleration = st.slider(
                "Simulation speed", 0.5, 8.0, 1.0, 0.5, help="Faster runs are for demos, not data."
            )

        st.divider()
        st.subheader("Fusion", anchor=False)
        confirm = st.slider(
            "Confirmation time", 1.0, 6.0, float(config.CONFIRM_SEC), 0.5,
            help="How long both sensors must agree before a fall is confirmed.",
        )
        immobile = st.slider(
            "Stillness threshold", 1.0, 4.0, float(config.IMMOBILE_RATIO), 0.1,
            help="Movement relative to the room baseline that counts as 'not moving'.",
        )
        audio = st.toggle(
            "Audible alert",
            value=True,
            key="audio_alert",
            help="Plays a short chime when a fall is confirmed and drives the red "
            "LED / buzzer on receiver board B (GPIO 6) while the alert is "
            "unacknowledged. A detector nobody hears is not an alarm.",
        )
        notify = st.toggle(
            "Remote notifications",
            value=True,
            key="notify_alert",
            help="Windows toast and Telegram for real hardware confirmations. "
            "Simulated runs never send remote alerts. A notification failure "
            "never stops the local alert.",
        )
        st.caption(
            "Telegram: "
            + ("configured" if telegram_configured() else "not configured (see docs/telegram-setup.md)")
        )
        if st.button("Send test alert", width="stretch", key="test_notifications"):
            result = send_test_alert(
                chime=True, windows=True, telegram=telegram_configured()
            )
            st.session_state["notification_test"] = result
            # Pulse receiver board B's red LED / buzzer for ~2 s on the next
            # few live reruns so the output can be checked without a real fall.
            st.session_state["board_test_until"] = time.monotonic() + 2.0
        previous = st.session_state.get("notification_test")
        if previous:
            st.caption(
                "Last test — "
                + " · ".join(f"{name}: {'ok' if ok else 'failed'}" for name, ok in previous.items())
            )

        st.divider()
        st.subheader("Data", anchor=False)
        session = st.text_input(
            "Session label",
            value=config.SESSION_LABEL,
            placeholder="P1-D1-R1",
            help="Set this before recording. Each session then writes to its own "
            "folder, so two sessions cannot merge into one events.csv.",
        )
        log = st.toggle("Write CSV to dataset/", value=True)
        target = config.session_dir(session)
        st.caption(f"Windows → `{target.name}/{config.WINDOW_CSV.name}`\n\nEvents → `{target.name}/{config.EVENT_CSV.name}`")
        st.caption(
            "Phone or another laptop? Run `python tools/share_monitor.py` and open the "
            "link it prints — that screen is read-only, these controls stay here."
        )

    return {
        "mode": mode,
        "csi_port": csi_port,
        "radar_port": radar_port,
        "acceleration": acceleration,
        "confirm": confirm,
        "immobile": immobile,
        "audio": audio,
        "notify": notify,
        "log": log,
        "session": session,
    }


def viewer_sidebar(slot: dict) -> None:
    with st.sidebar:
        st.subheader("Remote view", anchor=False)
        st.caption(
            "Read-only live view of the monitor running on the host laptop. "
            "Source, fusion settings, recording and alert tests stay on that laptop."
        )
        with slot["lock"]:
            label = slot.get("label")
        st.caption(f"Showing: {label}" if label else "Showing: waiting for the host laptop")


def status_block(state: str, reason: str) -> None:
    label, blurb = STATE_META.get(state, (state.title(), ""))
    if state == "confirmed":
        st.error(f"**{label}** — {reason}", icon=":material/personal_injury:")
    elif state == "uncertain":
        st.warning(f"**{label}** — {reason}", icon=":material/visibility:")
    elif state == "candidate":
        st.info(f"**{label}** — {reason}", icon=":material/hourglass_top:")
    else:
        st.success(f"**{label}** — {blurb}", icon=":material/check_circle:")


def history_frame(snapshot: dict) -> pd.DataFrame:
    rows = snapshot["history"]
    if not rows:
        return pd.DataFrame(columns=["elapsed", "movement", "csi_probability"])
    frame = pd.DataFrame(rows)
    start = frame["ts"].iloc[0]
    return pd.DataFrame(
        {
            "elapsed": frame["ts"] - start,
            "movement": frame["motion_rel"],
            "csi_probability": frame["csi_prob"],
        }
    )


def events_frame(snapshot: dict) -> pd.DataFrame:
    rows = snapshot["events"]
    if not rows:
        return pd.DataFrame(
            columns=["elapsed", "state", "reason", "csi_prob", "radar_fall", "latency_s"]
        )
    frame = pd.DataFrame(rows)
    first = frame["ts"].min()
    return pd.DataFrame(
        {
            "elapsed": (frame["ts"] - first).round(1),
            "state": frame["state"],
            "reason": frame["reason"],
            "csi_prob": frame["csi_prob"],
            "radar_fall": frame["radar_fall"].astype(bool),
            "latency_s": pd.to_numeric(frame["latency_s"], errors="coerce"),
        }
    )


ALERT_VISIBLE_S = 1.5


def maybe_alert(snapshot: dict, enabled: bool, notify: bool = True) -> None:
    """Chime once per confirmed fall; see `chime_due` for the timing rules."""
    latest = next((event for event in snapshot["events"] if event["state"] == "confirmed"), None)
    latest_ts = latest["ts"] if latest else None

    # Local chime first: it must not wait on a network call.
    if enabled and chime_due(latest_ts, st.session_state, time.monotonic(), hold=ALERT_VISIBLE_S):
        st.audio(alert_wav(), format="audio/wav", autoplay=True)

    if notify and not snapshot["synthetic"] and notify_due(latest_ts, st.session_state):
        # Remote channels run in a daemon thread. Telegram can take seconds to
        # fail; a caregiver's local alarm must never wait for it. Remote alerts
        # are suppressed for simulated runs: a demo must not page anyone.
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        threading.Thread(target=send_possible_fall, args=(stamp,), daemon=True).start()


def remote_pill(label: str) -> None:
    """Slim banner so a phone viewer knows this screen is read-only and live."""
    st.markdown(
        '<div class="ss-remote"><span class="dot"></span><span>'
        "<b>Read-only live view</b> — controls are on the laptop running the monitor"
        f'<span class="what"> · {label} · updated {time.strftime("%H:%M:%S")}</span>'
        "</span></div>",
        unsafe_allow_html=True,
    )


def render(
    engine: Engine,
    audio: bool = True,
    notify: bool = True,
    pill: str | None = None,
    drive_board: bool = False,
) -> None:
    snapshot = engine.snapshot()

    if pill:
        remote_pill(pill)

    if snapshot["synthetic"]:
        st.warning(
            "Simulated data — a scripted scenario, not a measurement. "
            "Nothing here belongs in a results table.",
            icon=":material/science:",
        )

    latest = next((event for event in snapshot["events"] if event["state"] == "confirmed"), None)
    acknowledged = (
        snapshot["state"] == "confirmed"
        and latest is not None
        and st.session_state.get("ack_ts") == latest["ts"]
    )
    if acknowledged:
        st.info(
            f"**Fall confirmed — acknowledged at {st.session_state.get('ack_time', '—')}.** "
            "Monitoring continues; a new event will alert again.",
            icon=":material/check_circle:",
        )
    else:
        status_block(snapshot["state"], snapshot["events"][0]["reason"] if snapshot["events"] else "")
    if snapshot["state"] == "confirmed" and latest is not None and not acknowledged:
        if st.button("Acknowledge alert", key="acknowledge_alert"):
            st.session_state["ack_ts"] = latest["ts"]
            st.session_state["ack_time"] = time.strftime("%H:%M:%S")
    maybe_alert(snapshot, audio and not acknowledged, notify)

    if drive_board:
        # Only the operator's laptop writes to board B's serial port, never a
        # remote viewer. Simulated engines have no set_board_alert (no-op).
        setter = getattr(getattr(engine, "source", None), "set_board_alert", None)
        if callable(setter):
            testing = time.monotonic() < float(
                st.session_state.get("board_test_until", 0.0)
            )
            setter(testing or board_alert_due(snapshot, audio, acknowledged))

    with st.container(horizontal=True):
        st.metric("Windows analysed", snapshot["windows"], border=True)
        st.metric("Packets", f"{snapshot['packets']:,}", border=True)
        st.metric("Confirmed", snapshot["confirmed"], border=True)
        st.metric("Escalated", snapshot["uncertain"], border=True)
        st.metric(
            "Detector",
            "Learned model" if snapshot["csi_kind"] == "model" else "Heuristic",
            border=True,
        )
        activity = snapshot["activity"]
        st.metric(
            "Activity",
            "Still (posture unknown)" if activity == "unknown" else activity.title(),
            border=True,
            help=(
                f"confidence {snapshot['activity_conf']:.0%} · "
                f"{snapshot['activity_kind']} classifier"
            ),
        )

    if snapshot["activity_kind"] == "heuristic":
        st.caption(
            "Activity is a rule: walking, bending and falling are observable from CSI. "
            "Sitting, standing and lying need a model trained on real windows "
            "(`python -m software.train --task activity`)."
        )

    left, right = st.columns([2, 1], vertical_alignment="top")

    with left, st.container(border=True):
        st.subheader("Movement and CSI fall probability", anchor=False)
        frame = history_frame(snapshot)
        if frame.empty:
            st.caption("Waiting for the first 2 s window…")
        else:
            st.line_chart(
                frame.set_index("elapsed"),
                y=["movement", "csi_probability"],
                height=260,
                alt="Movement relative to baseline and CSI fall probability over time",
            )

    with right, st.container(border=True):
        st.subheader("Radar", anchor=False)
        if not snapshot["radar_available"]:
            st.caption("No radar frames. Running CSI-only — decisions say so.")
        else:
            st.metric("Presence", "Present" if snapshot["radar_presence"] else "Clear")
            st.metric("Fall state", "Asserted" if snapshot["radar_fall"] else "Clear")
            st.metric("Radar motion", f"{snapshot['radar_motion']}/255")
            age = snapshot["radar_age"]
            st.caption(f"Last frame {age:.1f} s ago" if age else "—")

    with st.container(border=True):
        st.subheader("Subcarrier profile", anchor=False)
        st.caption("Per-subcarrier amplitude, normalised. Shape changes with room layout.")
        st.area_chart(
            pd.DataFrame(
                {
                    "subcarrier": range(len(snapshot["amplitude"])),
                    "amplitude": snapshot["amplitude"],
                }
            ).set_index("subcarrier"),
            height=180,
            alt="Normalised amplitude per subcarrier for the latest window",
        )

    with st.container(border=True):
        st.subheader("Decision log", anchor=False)
        table = events_frame(snapshot)
        if table.empty:
            st.caption("No decisions yet.")
        else:
            st.dataframe(table, hide_index=True, height=220, alt="Recent ShadowSense decisions")

    errors = snapshot["errors"]
    if errors:
        st.error("Source errors: " + "; ".join(errors[:3]), icon=":material/error:")


def main() -> None:
    st.markdown(MOBILE_CSS, unsafe_allow_html=True)
    st.title("ShadowSense live monitor")
    st.caption(
        "Camera-free fall detection · Wi-Fi CSI + 60 GHz radar · "
        "an engineering demonstrator, not a certified medical device"
    )

    slot = _session_slot()
    operator = is_operator()

    if operator:
        options = operator_sidebar()
        try:
            engine = get_engine(
                options["mode"],
                options["csi_port"],
                options["radar_port"],
                options["acceleration"],
                options["session"],
            )
        except Exception as exc:  # noqa: BLE001 - show the reason instead of a traceback
            st.error(f"Could not start: {exc}", icon=":material/error:")
            st.stop()
            return

        with slot["lock"]:
            engine.fusion.confirm_sec = options["confirm"]
            engine.fusion.immobile_ratio = options["immobile"]
            engine.logger.enabled = options["log"]

        if st.sidebar.button("Reset session", icon=":material/restart_alt:", width="stretch"):
            with slot["lock"]:
                engine.reset()
            st.session_state.pop("alert_ts", None)
            st.session_state.pop("alert_at", None)
            st.session_state.pop("ack_ts", None)
            st.session_state.pop("ack_time", None)
            st.session_state.pop("notified_ts", None)
            st.session_state.pop("board_test_until", None)
        pill = None
    else:
        # Phone, other laptop, tunnel: read-only. Never builds an engine, never
        # sends remote notifications, never changes the host's settings.
        options = {"audio": True, "notify": False}
        viewer_sidebar(slot)
        pill = slot.get("label") or "live session"

    @st.fragment(run_every=0.5)
    def live() -> None:
        with slot["lock"]:
            current = slot["engine"]
            if current is not None:
                current.poll()
            label = slot.get("label") or pill or "live session"
        if current is None:
            st.info(
                "Waiting for the laptop running the monitor to open its control page. "
                "This screen checks again every half second.",
                icon=":material/hourglass_top:",
            )
            return
        render(
            current,
            options["audio"],
            options["notify"],
            pill=label if not operator else None,
            drive_board=operator,
        )

    live()


if __name__ == "__main__":
    main()
