"""Shop-floor dashboard for the simulation (Streamlit).

Stand-alone:
    streamlit run scenario/dashboard.py

Embedded in another Streamlit app (e.g. next to the agent's chat):
    from scenario.dashboard import render_dashboard, render_controls
    render_controls(sc)        # optional: preset, clock and event controls
    render_dashboard(sc)       # the board itself; reads only, except the approval buttons

The dashboard never consumes sc.poll_events(); that feed belongs to the agent.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # so `streamlit run` finds the package

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from scenario import PRESETS, approve, call_tool, load_preset, pending_requests, reject  # noqa: E402
from scenario.scheduler import job_finish_times  # noqa: E402

# operation state -> legend text, and per theme: fill, label ink
OP_LABEL = {"done": "Done", "running": "Running", "planned": "Planned", "interrupted": "Interrupted"}
THEMES = {
    "light": {"surface": "#ffffff", "ink": "#191919", "muted": "#666666", "grid": "#e7e7e7", "axis": "#c2c2c2",
              "ops": {"done": ("#c2c2c2", "#191919"), "running": ("#257de0", "#ffffff"),
                      "planned": ("#b6d5f8", "#191919"), "interrupted": ("#dc3c3d", "#ffffff")}},
    "dark": {"surface": "#191919", "ink": "#efefef", "muted": "#9c9c9c", "grid": "#303030", "axis": "#474747",
             "ops": {"done": ("#474747", "#efefef"), "running": ("#338ced", "#ffffff"),
                     "planned": ("#0e3d7e", "#efefef"), "interrupted": ("#dc3c3d", "#ffffff")}},
}


def _theme():
    try:
        return THEMES["dark" if st.context.theme.type == "dark" else "light"]
    except Exception:
        return THEMES["light"]
MACHINE_BADGE = {
    "running": ":blue-badge[:material/play_arrow: Running]",
    "idle": ":gray-badge[:material/pause: Idle]",
    "down": ":red-badge[:material/warning: Down]",
    "maintenance": ":orange-badge[:material/build: Maintenance]",
}
EVENT_ICON = {"alarm": ":material/warning:", "machine_repaired": ":material/check_circle:",
              "maintenance_started": ":material/build:", "maintenance_finished": ":material/build:",
              "job_finished": ":material/inventory_2:"}
# simulated minutes per real second; 1/60 is real time
SPEEDS = [1 / 60, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60]


def _speed_label(v):
    return "real time" if v < 0.05 else f"{v:g} min/s"


def _clock(sc, t):
    h, m = map(int, sc.settings["clock_origin"].split(":"))
    return datetime.fromisoformat(sc.settings["scenario_date"]) + timedelta(hours=h, minutes=m + t)


# ---------------------------------------------------------------- board

def render_dashboard(sc, show_truth=False):
    sc.sync()
    k = sc.kpis()
    schedule = sc.projected_schedule()  # work waiting on a stopped machine slides right with the clock
    finish = job_finish_times(schedule)
    projected_late = sum(max(0, finish[j["id"]] - j["due"]) for j in sc.jobs)

    cols = st.columns(4)
    day, hhmm = sc.fmt(sc.now).rsplit(" ", 1)
    cols[0].metric(f"Time, {day}", hhmm)
    cols[1].metric("Jobs finished", f"{k['jobs_finished']} / {k['jobs_total']}")
    cols[2].metric("Finished late", len(k["finished_late"]),
                   help="Jobs already finished after their due time: " + (", ".join(k["finished_late"]) or "none"))
    cols[3].metric("Scheduled lateness", f"{projected_late} min",
                   help="Sum over all jobs of finish minus due, using actual times for finished operations "
                        "and planned times for the rest. While a machine is stopped this assumes it comes "
                        "back right now, so the figure grows every minute until the machine returns or a "
                        "new schedule is approved.")

    for col, mid in zip(st.columns(4), sc.machines):
        r = call_tool(sc, "get_machine_status", {"machine_id": mid}, log=False)["result"]
        with col.container(border=True):
            st.markdown(f"**{mid}** · {r['name']}  \n{MACHINE_BADGE[r['status']]}")
            if r["alarm"]:
                st.caption(f"Alarm {r['alarm']['code']} {r['alarm']['title']}, since {r['alarm']['since'][6:]}")
            op = r["current_operation"] or r["interrupted_operation"]
            if op:
                verb = "Working on" if r["current_operation"] else "Interrupted"
                st.caption(f"{verb}: {op['op_id']} {op['job_name']} ({op['capability']}), "
                           f"{op['start'][6:]}–{op['end'][6:]}")
            elif r["next_operation"]:
                st.caption(f"Next: {r['next_operation']['op_id']} at {r['next_operation']['start'][6:]}")
            else:
                st.caption("No more work scheduled")

    st.altair_chart(_gantt(sc, schedule), width="stretch")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Events", anchor=False)
        if not sc.events:
            st.caption("Nothing has happened yet.")
        for e in reversed(sc.events[-10:]):
            st.markdown(f"{EVENT_ICON.get(e['type'], '')} {e['text']}")
    with right:
        st.subheader("Waiting for approval", anchor=False)
        pending = pending_requests(sc)
        if not pending:
            st.caption("No requests. Write tools called by the agent show up here.")
        for req in pending:
            with st.container(border=True):
                st.markdown(f"**{req['request_id']}** · {req['summary']}")
                a, b = st.columns(2)
                a.button("Approve", key=f"ok{req['request_id']}", type="primary", width="stretch",
                         on_click=approve, args=(sc, req["request_id"]))
                b.button("Reject", key=f"no{req['request_id']}", width="stretch",
                         on_click=reject, args=(sc, req["request_id"], "Rejected on the dashboard"))

    jobs_tab, calls_tab, log_tab = st.tabs(["Jobs", "Tool calls", "Maintenance log"])
    with jobs_tab:
        st.dataframe(_jobs_table(sc, schedule, finish), hide_index=True, width="stretch")
    with calls_tab:
        if sc.call_log:
            st.dataframe(pd.DataFrame(sc.call_log)[::-1], hide_index=True, width="stretch")
        else:
            st.caption("No tool calls yet.")
    with log_tab:
        log = pd.DataFrame(sc.maintenance_log)[::-1]
        st.dataframe(log[["id", "date", "machine_id", "type", "alarm_code", "description", "status"]],
                     hide_index=True, width="stretch")

    if show_truth:
        with st.container(border=True):
            st.markdown("**Presenter view: true on the floor, not in the records**")
            hidden, repairs = sc.truth["hidden_maintenance"], sc.truth["repair_done"]
            for mid, h in hidden.items():
                st.markdown(f"- {mid} is really down for unlogged maintenance since {sc.fmt(h['since'])[6:]}, "
                            f"until {sc.fmt(h['until'])[6:]}: {h['description']}")
            for mid, t in repairs.items():
                st.markdown(f"- {mid} will really be repaired at {sc.fmt(t)[6:]}")
            if not hidden and not repairs:
                st.caption("Records and floor agree.")


def _gantt(sc, schedule):
    rows = [{"Machine": o["machine_id"], "Operation": o["op_id"], "Job": sc.job(o["job_id"])["name"],
             "Step": o["capability"], "State": OP_LABEL[o["status"]],
             "start": _clock(sc, o["start"]), "end": _clock(sc, o["end"]),
             "From": sc.fmt(o["start"])[6:], "To": sc.fmt(o["end"])[6:],
             "mid": _clock(sc, (o["start"] + o["end"]) / 2), "wide": o["end"] - o["start"] >= 30}
            for o in schedule]
    df = pd.DataFrame(rows)
    last = max(max(o["end"] for o in schedule), sc.now, 540) + 30
    x_scale = alt.Scale(domain=[_clock(sc, 0), _clock(sc, last)])
    th = _theme()
    states = list(OP_LABEL.values())
    fills, inks = [th["ops"][k][0] for k in OP_LABEL], [th["ops"][k][1] for k in OP_LABEL]
    y = alt.Y("Machine:N", sort=list(sc.machines), title=None,
              axis=alt.Axis(labelFontSize=13, labelFontWeight="bold", ticks=False, domain=False, labelPadding=8,
                            labelColor=th["ink"]),
              scale=alt.Scale(paddingInner=0.3, paddingOuter=0.2))
    bars = alt.Chart(df).mark_bar(cornerRadius=4, height=alt.RelativeBandSize(1), stroke=th["surface"], strokeWidth=2).encode(
        x=alt.X("start:T", scale=x_scale, title=None,
                axis=alt.Axis(format="%H:%M", tickCount="hour", gridColor=th["grid"], domainColor=th["axis"],
                              labelColor=th["muted"], tickColor=th["axis"], labelFontSize=11)),
        x2="end:T", y=y,
        color=alt.Color("State:N", scale=alt.Scale(domain=states, range=fills),
                        legend=alt.Legend(orient="top", title=None, labelColor=th["muted"], symbolType="square",
                                          labelFontSize=12)),
        tooltip=["Operation", "Job", "Step", "State", "From", "To"])
    labels = alt.Chart(df[df["wide"]]).mark_text(fontSize=11).encode(
        x=alt.X("mid:T", scale=x_scale), y=y, text="Operation",
        color=alt.Color("State:N", legend=None,
                        scale=alt.Scale(domain=states, range=inks)),
        tooltip=["Operation", "Job", "Step", "State", "From", "To"])
    # every stop the records know about stays on the chart; one still going on reaches the "now" line
    stops = [{"Machine": s["machine_id"], "Stopped": s["reason"],
              "start": _clock(sc, s["start"]), "end": _clock(sc, sc.now if s["end"] is None else s["end"]),
              "mid": _clock(sc, (s["start"] + (sc.now if s["end"] is None else s["end"])) / 2),
              "From": sc.fmt(s["start"])[6:], "To": "still stopped" if s["end"] is None else sc.fmt(s["end"])[6:],
              "wide": (sc.now if s["end"] is None else s["end"]) - s["start"] >= 60}
             for s in sc.stoppages if (sc.now if s["end"] is None else s["end"]) > s["start"]]
    sdf = pd.DataFrame(stops, columns=["Machine", "Stopped", "start", "end", "mid", "From", "To", "wide"])
    red = th["ops"]["interrupted"][0]
    band = alt.Chart(sdf).mark_bar(height=alt.RelativeBandSize(1), color=red, opacity=0.3, cornerRadius=4,
                                   stroke=red, strokeWidth=1, strokeOpacity=1).encode(
        x=alt.X("start:T", scale=x_scale), x2="end:T", y=y, tooltip=["Machine", "Stopped", "From", "To"])
    band_labels = alt.Chart(sdf[sdf["wide"].astype(bool)]).mark_text(fontSize=11, color=th["ink"]).encode(
        x=alt.X("mid:T", scale=x_scale), y=y, text="Stopped", tooltip=["Machine", "Stopped", "From", "To"])
    now = pd.DataFrame({"t": [_clock(sc, sc.now)], "label": [f"now {sc.fmt(sc.now)[6:]}"]})
    rule = alt.Chart(now).mark_rule(color=th["ink"], strokeWidth=1.5).encode(x=alt.X("t:T", scale=x_scale))
    tag = alt.Chart(now).mark_text(align="left", dx=4, dy=-4, baseline="bottom", color=th["ink"],
                                   fontSize=11).encode(x=alt.X("t:T", scale=x_scale), y=alt.value(0),
                                                       text="label")
    return (band + band_labels + bars + labels + rule + tag).resolve_scale(color="independent").properties(
        height=230, padding={"top": 14, "left": 0, "right": 10, "bottom": 0},
        background="transparent").configure_view(stroke=None)


def _jobs_table(sc, schedule, finish):
    rows = []
    for j in sc.jobs:
        ops = [o for o in schedule if o["job_id"] == j["id"]]
        done = sum(o["status"] == "done" for o in ops)
        state = ("Finished" if done == len(ops) else
                 "Interrupted" if any(o["status"] == "interrupted" for o in ops) else
                 "In progress" if any(o["status"] == "running" for o in ops) else "Waiting")
        late = max(0, finish[j["id"]] - j["due"])
        rows.append({"Job": j["id"], "Part": j["name"], "State": state, "Steps done": f"{done} / {len(ops)}",
                     "Due": sc.fmt(j["due"])[6:],
                     "Finish (actual or planned)": sc.fmt(finish[j["id"]])[6:],
                     "Late (min)": late})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- controls

def render_controls(sc_key="sc"):
    """Sidebar controls. Keeps the simulation in st.session_state[sc_key] and returns it."""
    ss = st.session_state
    if sc_key not in ss:
        ss[sc_key] = load_preset("example2")
        ss["clock_running"] = False
    sc = ss[sc_key]

    def reset():
        ss[sc_key] = load_preset(ss["preset"], noise=ss["noise"] / 100, seed=ss["seed"])
        ss["clock_running"] = False

    def toggle_clock():
        if ss["clock_running"]:
            sc.stop_clock()
        else:
            sc.start_clock(ss["speed"])
        ss["clock_running"] = not ss["clock_running"]

    def change_speed():
        if ss["clock_running"]:
            sc.stop_clock()
            sc.start_clock(ss["speed"])

    def step(minutes):
        sc.sync()
        sc.advance(minutes)
        change_speed()  # re-anchor the wall clock after a manual jump

    with st.sidebar:
        st.header("Scenario")
        st.selectbox("Preset", list(PRESETS), index=list(PRESETS).index("example2"), key="preset",
                     help="  \n".join(f"**{k}**: {v}" for k, v in PRESETS.items()))
        a, b = st.columns(2)
        a.number_input("Duration noise ±%", 0, 50, 0, 5, key="noise",
                       help="Actual operation durations vary around the plan by up to this much.")
        b.number_input("Seed", 0, 999, 0, key="seed")
        st.button("Load preset", on_click=reset, width="stretch")

        st.header("Clock")
        st.select_slider("Speed (simulated minutes per real second)", SPEEDS, value=5, key="speed",
                         format_func=_speed_label, on_change=change_speed,
                         help="Takes effect immediately, also while the clock is running. "
                              "The board refreshes once per second.")
        per_hour = 60 / ss["speed"]
        st.caption("One simulated hour takes "
                   + (f"{per_hour:g} s" if per_hour < 120 else f"{per_hour / 60:g} min") + " of real time.")
        st.button(":material/pause: Pause" if ss["clock_running"] else ":material/play_arrow: Run",
                  on_click=toggle_clock, type="primary", width="stretch")
        a, b = st.columns(2)
        a.button("+10 min", on_click=step, args=(10,), width="stretch")
        b.button("+1 hour", on_click=step, args=(60,), width="stretch")

        st.header("Inject an event")
        with st.expander("Machine alarm"):
            mid = st.selectbox("Machine", list(sc.machines), key="alarm_machine")
            entries = [e for e in sc.manual if sc.machines[mid]["type"] in e["applies_to"]]
            code = st.selectbox("Alarm", [e["alarm_code"] for e in entries],
                                format_func=lambda c: f"{c} {next(e['title'] for e in entries if e['alarm_code'] == c)}")
            repair = st.number_input("True repair time (min)", 5, 600, 60, 5,
                                     help="Hidden from the tools; the machine comes back after this long.")
            st.button("Raise alarm", on_click=lambda: (sc.sync(), sc.push_alarm(mid, code, repair)),
                      width="stretch")
        with st.expander("Ad-hoc maintenance"):
            mmid = st.selectbox("Machine", list(sc.machines), key="maint_machine")
            dur = st.number_input("Duration (min)", 10, 600, 60, 10)
            logged = st.checkbox("Logged in the system", True,
                                 help="Untick to reproduce example 3: the machine stops, the records do not change.")
            st.button("Start maintenance", width="stretch",
                      on_click=lambda: (sc.sync(), sc.start_maintenance(mmid, "Ad-hoc maintenance (dashboard)",
                                                                        dur, logged)))

        st.header("Without the agent")
        exclude = st.multiselect("Treat as unavailable", list(sc.machines),
                                 help="Machines a human knows are not free, whatever the records say.")

        def propose():
            plan = call_tool(sc, "reschedule", {"exclude_machines": exclude})
            if plan["ok"]:
                call_tool(sc, "apply_schedule", {"plan_id": plan["result"]["plan_id"]})

        st.button("Propose a new schedule", on_click=propose, width="stretch",
                  help="Calls reschedule and apply_schedule the way the agent would; "
                       "the request then waits for approval.")
        st.toggle("Presenter view (hidden truth)", key="show_truth")
    return sc


def main():
    st.set_page_config(page_title="Shop-floor simulation", layout="wide")
    st.markdown("<style>.block-container{padding-top:2.2rem}</style>", unsafe_allow_html=True)
    sc = render_controls()
    st.title("Flexible cell: live board", anchor=False)

    @st.fragment(run_every=1.0 if st.session_state["clock_running"] else None)
    def board():
        render_dashboard(sc, st.session_state.get("show_truth", False))

    board()


if __name__ == "__main__":
    main()
