"""Turn the morning run on or off."""
from contextlib import closing
from datetime import datetime, time

import streamlit as st

import autopilot
import database
from app.filters import escape


def show(max_cvs):
    with closing(database.connect()) as db:
        settings, report = autopilot.settings(db), autopilot.last_run(db)
    state = f"every day at {settings['time']}" if settings["on"] else "off"
    with st.expander(f"⏰ Autopilot: {state}"):
        st.markdown("Every day your computer collects new jobs, looks for replies and shows one notification. "
                    "It never applies and never sends an email.")
        if report:
            (st.success if report["ok"] else st.warning)(
                f"Last run {datetime.fromisoformat(report['at']):%d.%m.%Y %H:%M}  \n" + escape(report["text"]).replace("\n", "  \n"))
        at = st.time_input("Time", time.fromisoformat(settings["time"]), step=900, key="autopilot_time")
        cvs = st.checkbox(f"Also make CVs for the best new jobs (at most {max_cvs} per day, uses your Claude plan)",
                          settings["cvs"], key="autopilot_cvs")
        st.caption("The computer must be on and you must be logged in. If it was off at that time, the run starts later.")
        left, right = st.columns(2)
        changed = not settings["on"] or (f"{at:%H:%M}", cvs) != (settings["time"], settings["cvs"])
        if left.button("Save changes" if settings["on"] else "Turn on", key="autopilot_on", type="primary",
                       disabled=not changed, width="stretch"):
            _change(autopilot.turn_on, f"{at:%H:%M}", cvs)
        if settings["on"] and right.button("Turn off", key="autopilot_off", width="stretch"):
            _change(autopilot.turn_off)


def _change(action, *values):
    try:
        with st.spinner("Changing the Windows task..."), closing(database.connect()) as db:
            action(db, *values)
    except autopilot.AutopilotError as error:
        st.error(escape(str(error)))
    else:
        st.rerun()
