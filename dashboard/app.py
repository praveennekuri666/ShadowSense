"""ShadowSense | Full Working Simulation.

    streamlit run dashboard/app.py

A synthetic Wi-Fi CSI demonstration: generated amplitude windows, a classifier
trained only on those generated windows, and an honest warning that none of it
is a measurement. The real hardware view lives in `dashboard/monitor.py`.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from software.alerts import chime_wav
from software.notifications import send_test_alert, telegram_configured
from software.synthetic_csi import (
    ACTIVITIES,
    SEQUENCE,
    SUBSCARRIERS,
    WINDOW_SECONDS,
    build_demo_model,
    generate_window,
)

st.set_page_config(
    page_title="ShadowSense | Full Working Simulation",
    page_icon="🛰️",
    layout="wide",
)

ACTIVITY_STYLE = {
    "walking": "#1D4ED8",
    "sitting": "#7C3AED",
    "standing": "#059669",
    "lying": "#64748B",
    "bending": "#D97706",
    "falling": "#DC2626",
    "empty": "#0F172A",
}

st.markdown(
    """
    <style>
      .block-container { padding-top: 2.4rem; }
      h1 { font-size: 2.35rem !important; font-weight: 700 !important; letter-spacing: -0.02em; }
      .warning-box {
          background: #fff6d6;
          color: #5b4700;
          border-radius: 8px;
          padding: 0.85rem 1rem;
          font-size: 0.95rem;
          line-height: 1.45;
          margin: 0.6rem 0 1.2rem 0;
      }
      .alert-box {
          background: #e9f7ef;
          color: #14532d;
          border-radius: 8px;
          padding: 0.85rem 1rem;
          font-size: 0.95rem;
          margin: 0.2rem 0 1.4rem 0;
      }
      .alert-box.active { background: #fdeaea; color: #842029; }
      .prediction {
          font-size: 2.15rem;
          font-weight: 700;
          letter-spacing: 0.04em;
          line-height: 1.15;
          margin: 0.1rem 0 0.7rem 0;
      }
      .prediction.idle { color: #9aa2ad; }
      .conf-track {
          background: #e6ebf2;
          height: 10px;
          border-radius: 5px;
          overflow: hidden;
          margin: 0.3rem 0 0.35rem 0;
      }
      .conf-fill { background: #0b6bcb; height: 100%; border-radius: 5px; }
      div[data-testid="stMetricValue"] { font-size: 1.9rem; font-weight: 500; }
      div[data-testid="stMetricLabel"] { font-size: 0.9rem; }
      table.recent-windows {
          width: 100%;
          border-collapse: collapse;
          table-layout: fixed;
          font-size: 12px;
          font-variant-numeric: tabular-nums;
      }
      table.recent-windows th {
          background: #f0f2f6;
          color: #5c6370;
          font-weight: 500;
          font-size: 11px;
          text-align: left;
          padding: 7px 6px;
          border-bottom: 1px solid #e6ebf2;
          white-space: normal;
          word-break: break-word;
          vertical-align: bottom;
      }
      table.recent-windows td {
          padding: 8px;
          border-bottom: 1px solid #eef1f6;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource(show_spinner="Training the synthetic demo classifier…")
def demo_model():
    return build_demo_model()


@st.cache_data(show_spinner=False)
def alert_wav() -> bytes:
    return chime_wav()


def _defaults() -> None:
    ss = st.session_state
    ss.setdefault("running", False)
    ss.setdefault("windows", [])
    ss.setdefault("processed", 0)
    ss.setdefault("heatmap", None)
    ss.setdefault("prediction", "—")
    ss.setdefault("confidence", 0.0)
    ss.setdefault("alert", None)
    ss.setdefault("alert_until", 0.0)
    ss.setdefault("events", [])
    ss.setdefault("seq_index", 0)
    ss.setdefault("last_pred", None)
    ss.setdefault("seed", 2026)
    ss.setdefault("test_result", None)


def _reset() -> None:
    ss = st.session_state
    for key in (
        "windows",
        "processed",
        "heatmap",
        "prediction",
        "confidence",
        "alert",
        "alert_until",
        "events",
        "seq_index",
        "last_pred",
        "seed",
        "test_result",
    ):
        ss.pop(key, None)
    ss["running"] = False
    _defaults()


def _advance(activity: str, noise: float, room: float, movement: float, model) -> None:
    """Generate one new 5 s window and classify it."""
    ss = st.session_state
    index = int(ss["processed"])
    rng = np.random.default_rng(int(ss["seed"]) + index)
    amp = generate_window(
        activity,
        noise=noise,
        room_factor=room,
        movement=movement,
        t0=index * WINDOW_SECONDS,
        rng=rng,
    )
    label, confidence = model.predict(amp)
    stamp = time.strftime("%H:%M:%S")

    ss["windows"].append(
        {
            "time": stamp,
            "simulated_activity": activity,
            "model_prediction": label,
            "confidence": round(float(confidence), 3),
            "noise": round(float(noise), 3),
            "room_factor": round(float(room), 2),
        }
    )
    if len(ss["windows"]) > 240:
        del ss["windows"][:-240]

    ss["heatmap"] = amp
    ss["prediction"] = label
    ss["confidence"] = float(confidence)
    ss["processed"] = index + 1

    if label == "falling" and confidence >= 0.50 and ss["last_pred"] != "falling":
        ss["alert"] = {
            "time": stamp,
            "activity": activity,
            "confidence": float(confidence),
        }
        ss["alert_until"] = time.time() + 8.0
        ss["events"].append(
            {
                "time": stamp,
                "simulated_activity": activity,
                "model_prediction": label,
                "confidence": round(float(confidence), 3),
                "note": "Synthetic fall-like window; chime played.",
            }
        )
    ss["last_pred"] = label


def _sidebar() -> dict:
    ss = st.session_state
    with st.sidebar:
        st.subheader("Simulation controls", anchor=False)

        mode = st.radio(
            "Mode",
            ["Manual activity", "Automatic sequence"],
            key="mode",
        )
        automatic = mode == "Automatic sequence"

        if automatic:
            ss["activity_choice"] = SEQUENCE[ss["seq_index"] % len(SEQUENCE)]
        if "activity_choice" not in ss:
            ss["activity_choice"] = "standing"
        activity = st.selectbox(
            "Activity",
            ACTIVITIES,
            key="activity_choice",
            disabled=automatic,
        )

        noise = st.slider("RF / room noise", 0.0, 0.12, 0.04, 0.005, key="noise")
        room = st.slider("Room multipath factor", 0.5, 2.0, 1.0, 0.05, key="multipath")
        movement = st.slider("Movement intensity", 0.0, 3.0, 1.5, 0.05, key="movement")
        interval = st.slider("Update interval (ms)", 200, 3000, 1400, 100, key="interval")

        left, right = st.columns(2)
        if left.button("▶ Start", width="stretch"):
            ss["running"] = True
        if right.button("⏸ Stop", width="stretch"):
            ss["running"] = False
        if st.button("Reset session", width="stretch"):
            _reset()
            st.rerun()

        st.divider()
        st.caption(
            "Alert test: raises the same box and chime a real fall would, and sends "
            "a clearly marked test to the Windows toast and Telegram channels, so "
            "the path can be checked without a person falling. Synthetic falls in "
            "the simulation never send remote alerts."
        )
        if st.button("Test alert", width="stretch", key="test_alert"):
            stamp = time.strftime("%H:%M:%S")
            ss["alert"] = {"time": stamp, "activity": "test", "confidence": 1.0}
            # The remote test may block for a few seconds on a network timeout;
            # keep the box visible long enough that it cannot expire mid-test.
            ss["alert_until"] = time.time() + 30.0
            ss["events"].append(
                {
                    "time": stamp,
                    "simulated_activity": "test",
                    "model_prediction": "test",
                    "confidence": 1.0,
                    "note": "Operator test alert.",
                }
            )
            ss["test_result"] = send_test_alert(
                time.strftime("%Y-%m-%d %H:%M:%S"),
                windows=True,
                telegram=telegram_configured(),
            )
        if ss.get("test_result"):
            result = ss["test_result"]
            parts = [f"{name}: {'ok' if ok else 'failed'}" for name, ok in result.items()]
            if not telegram_configured():
                parts.append("telegram: not configured")
            st.caption("Last test — " + " · ".join(parts))

    return {
        "automatic": automatic,
        "activity": activity,
        "noise": noise,
        "room": room,
        "movement": movement,
        "interval": int(interval),
    }


def _metrics() -> None:
    ss = st.session_state
    processed = int(ss["processed"])
    prediction = ss["prediction"] if processed else "—"
    confidence = float(ss["confidence"]) if processed else 0.0

    system, latest, conf, count = st.columns([1.05, 1.55, 1.1, 1.1], gap="large")
    system.metric("System", "RUNNING" if ss["running"] else "STOPPED")
    latest.metric("Latest prediction", prediction.upper() if processed else "—")
    conf.metric("Confidence", f"{confidence * 100:.1f}%")
    count.metric("Windows processed", processed)


def _alert_box() -> None:
    ss = st.session_state
    if ss["alert"] and time.time() <= float(ss["alert_until"]):
        alert = ss["alert"]
        st.markdown(
            '<div class="alert-box active">'
            "<strong>SIMULATED FALL DETECTED</strong> · "
            f"{alert['time']} · confidence {alert['confidence'] * 100:.1f}% · "
            "synthetic signal only — no one has fallen."
            "</div>",
            unsafe_allow_html=True,
        )
        st.audio(alert_wav(), format="audio/wav", autoplay=True)
        if st.button("Acknowledge", key="acknowledge"):
            ss["events"].append(
                {
                    "time": time.strftime("%H:%M:%S"),
                    "simulated_activity": str(ss["prediction"]),
                    "model_prediction": str(ss["prediction"]),
                    "confidence": float(ss["confidence"]),
                    "note": "Acknowledged by operator.",
                }
            )
            ss["alert"] = None
            ss["alert_until"] = 0.0
            st.rerun()
    else:
        ss["alert"] = None
        st.markdown(
            '<div class="alert-box">No active simulated alert</div>',
            unsafe_allow_html=True,
        )


def _heatmap_figure(amp: np.ndarray | None) -> go.Figure:
    if amp is None:
        figure = go.Figure(
            go.Heatmap(
                z=np.zeros((SUBSCARRIERS, 2)),
                colorscale=[[0, "#e5e7eb"], [1, "#e5e7eb"]],
                showscale=False,
            )
        )
        figure.add_annotation(
            text="Press Start to generate synthetic CSI windows",
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
            font=dict(size=13, color="#64748b"),
        )
    else:
        figure = go.Figure(
            go.Heatmap(
                z=amp.T,
                x=np.linspace(0, WINDOW_SECONDS, amp.shape[0]),
                y=np.arange(SUBSCARRIERS),
                colorscale="Viridis",
                colorbar=dict(title="Synthetic amplitude", thickness=12, len=0.95),
                hovertemplate=(
                    "time %{x:.2f} s<br>subcarrier %{y}<br>"
                    "amplitude %{z:.2f}<extra></extra>"
                ),
            )
        )

    figure.update_layout(
        height=420,
        margin=dict(l=55, r=10, t=8, b=45),
        paper_bgcolor="white",
        plot_bgcolor="white",
        showlegend=False,
        font=dict(size=11),
    )
    figure.update_xaxes(
        title_text="Time (seconds)",
        range=[0, WINDOW_SECONDS],
        dtick=1,
        showgrid=False,
        zeroline=False,
    )
    figure.update_yaxes(
        title_text="Subcarrier",
        range=[0, SUBSCARRIERS],
        dtick=5,
        showgrid=False,
        zeroline=False,
    )
    return figure


def _recent_html() -> str:
    rows = st.session_state["windows"]
    headers = [
        ("time", "15%"),
        ("simulated_activity", "21%"),
        ("model_prediction", "21%"),
        ("confidence", "15%"),
        ("noise", "12%"),
        ("room_factor", "16%"),
    ]
    head = "".join(
        f'<th style="width:{width}">{label}</th>' for label, width in headers
    )
    if not rows:
        return (
            '<table class="recent-windows">'
            f"<thead><tr>{head}</tr></thead>"
            '<tbody><tr><td colspan="6">Press Start to generate windows.</td></tr></tbody>'
            "</table>"
        )
    body = "".join(
        "<tr>"
        f"<td>{row['time']}</td>"
        f"<td>{row['simulated_activity']}</td>"
        f"<td>{row['model_prediction']}</td>"
        f"<td>{row['confidence']:.3f}</td>"
        f"<td>{row['noise']:.3f}</td>"
        f"<td>{row['room_factor']:.2f}</td>"
        "</tr>"
        for row in rows[-8:][::-1]
    )
    return (
        f'<table class="recent-windows"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
    )


def _live_tab() -> None:
    ss = st.session_state
    left, right = st.columns([1.02, 1], gap="large")

    with left:
        st.subheader("CSI amplitude heatmap", anchor=False)
        st.plotly_chart(
            _heatmap_figure(ss["heatmap"]),
            width="stretch",
            config={"displayModeBar": False, "scrollZoom": False},
        )

    with right:
        st.subheader("Classifier output", anchor=False)
        processed = int(ss["processed"])
        prediction = ss["prediction"] if processed else "—"
        confidence = float(ss["confidence"]) if processed else 0.0
        css = "prediction idle" if not processed else "prediction"
        st.markdown(
            f'<div class="{css}">{prediction.upper() if processed else "—"}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="conf-track">'
            f'<div class="conf-fill" style="width:{max(0.0, min(1.0, confidence)) * 100:.1f}%"></div>'
            "</div>",
            unsafe_allow_html=True,
        )
        st.caption(f"Confidence: {confidence * 100:.1f}%")

        st.subheader("Recent windows", anchor=False)
        st.markdown(_recent_html(), unsafe_allow_html=True)


def _validation_tab(model) -> None:
    st.subheader("Synthetic model card", anchor=False)
    accuracy, trained, heldout, classes = st.columns(4, gap="large")
    accuracy.metric("Holdout accuracy", f"{model.accuracy * 100:.1f}%")
    trained.metric("Training windows", model.train_rows)
    heldout.metric("Holdout windows", model.test_rows)
    classes.metric("Activities", len(model.labels))

    st.markdown(
        '<div class="warning-box">'
        "The holdout score is measured on generated windows. It shows that the "
        "demo separates the shapes this simulator draws. It is not evidence that "
        "Wi-Fi CSI can recognise these activities in a real room."
        "</div>",
        unsafe_allow_html=True,
    )

    left, right = st.columns([1.1, 1], gap="large")
    with left:
        st.markdown("**Confusion matrix (synthetic holdout)**")
        confusion = go.Figure(
            go.Heatmap(
                z=model.confusion,
                x=list(model.labels),
                y=list(model.labels),
                colorscale="Blues",
                showscale=False,
                text=model.confusion,
                texttemplate="%{text}",
                hovertemplate="true %{y}<br>predicted %{x}<br>%{z} windows<extra></extra>",
            )
        )
        confusion.update_layout(
            height=420,
            margin=dict(l=55, r=10, t=10, b=70),
            paper_bgcolor="white",
            plot_bgcolor="white",
            font=dict(size=11),
        )
        confusion.update_xaxes(title_text="Predicted", tickangle=-35)
        confusion.update_yaxes(title_text="True", autorange="reversed")
        st.plotly_chart(
            confusion, width="stretch", config={"displayModeBar": False}
        )

    with right:
        st.markdown("**Per-activity scores**")
        st.dataframe(
            model.report.round(3),
            width="stretch",
            height=360,
        )

    st.caption(
        "The running dashboard uses this classifier only for generated signals. "
        "To train on real recordings: "
        "`python -m software.train --task activity --csv dataset/labelled_windows.csv`."
    )


def _history_tab() -> None:
    ss = st.session_state
    st.subheader("Simulated event history", anchor=False)
    if ss["events"]:
        frame = pd.DataFrame(ss["events"])
        st.dataframe(frame, hide_index=True, width="stretch", height=320)
        st.download_button(
            "Download events CSV",
            data=frame.to_csv(index=False).encode("utf-8"),
            file_name="shadowsense_simulated_events.csv",
            mime="text/csv",
        )
    else:
        st.info("No simulated falls recorded in this session yet.")

    st.caption(
        "This table is generated from a scripted simulator. It is not written to "
        "`dataset/`, and it must never be combined with measured recordings."
    )


def _hardware_tab() -> None:
    st.subheader("From simulation to hardware", anchor=False)
    st.markdown(
        """
The simulation tab generates patterns so the interface and decision rules can be
demonstrated before the boards arrive. Nothing here is measured. The real
pipeline is already in the repository:

| Simulation piece | Hardware replacement |
|---|---|
| `software/synthetic_csi.py` generator | `firmware/transmitter` + `firmware/receiver` (ESP32-S3 CSI) |
| Activity classifier on generated windows | `software/features.py` + `software/train.py --task activity` on labelled real windows |
| Fall prediction | `software/detector.py` + `software/fusion.py` (CSI + C1001 radar) |
| Event history | `software/logger.py` → `dataset/sessions/<label>/events.csv` |
| This page | `dashboard/monitor.py` (live engine view) |

Run the hardware view once a board answers:

```powershell
.\\.venv\\Scripts\\python.exe -m streamlit run dashboard/monitor.py
```

Order of work on hardware day is in `docs/wiring.md`: DFRobot example first,
then `radar_bridge`, then `receiver_merged`. A single radar reading is worth
more than any number on this page.
        """
    )
    st.warning(
        "A green box on this page means the generated signal was classified. "
        "It does not mean a person was detected or helped.",
        icon=":material/info:",
    )


def _main_panel(options: dict, model) -> None:
    ss = st.session_state
    if ss["running"]:
        activity = options["activity"]
        if options["automatic"]:
            activity = SEQUENCE[ss["seq_index"] % len(SEQUENCE)]
            ss["seq_index"] = int(ss["seq_index"]) + 1
        _advance(activity, options["noise"], options["room"], options["movement"], model)

    _metrics()
    _alert_box()

    live, validation, history, hardware = st.tabs(
        ["Live sensing", "Model & validation", "Event history", "Hardware migration"]
    )
    with live:
        _live_tab()
    with validation:
        _validation_tab(model)
    with history:
        _history_tab()
    with hardware:
        _hardware_tab()


def main() -> None:
    _defaults()
    st.title("🛰️ ShadowSense | Full Working Simulation")
    st.caption("Synthetic Wi-Fi CSI activity and fall-detection software prototype")
    st.markdown(
        '<div class="warning-box"><strong>SIMULATION ONLY:</strong> generated '
        "signals are artificial CSI-like patterns, not measured Wi-Fi CSI. The "
        "holdout score is synthetic and does not validate real-world fall "
        "detection. Not for medical or emergency use.</div>",
        unsafe_allow_html=True,
    )

    options = _sidebar()
    model = demo_model()

    run_every = f"{options['interval']}ms" if st.session_state["running"] else None

    @st.fragment(run_every=run_every)
    def panel() -> None:
        if st.session_state["alert"] and time.time() > float(st.session_state["alert_until"]):
            st.session_state["alert"] = None
        _main_panel(options, model)

    panel()


main()
