"""Everything about CVs in the dashboard: progress line, buttons and the preview window."""
from contextlib import closing
from pathlib import Path

import streamlit as st

import apply_routes
import database
import make_drafts
from app.filters import escape
from drafts import store

VERDICTS = {"GREENLIT": "✅ Good match", "BORDERLINE": "⚠ Borderline", "NOT ADVISED": "✋ Not advised"}


def load():
    with closing(database.connect()) as db:
        return store.all_drafts(db)


def generate(job_id, anyway=False):
    """Runs when a "Generate CV" button is clicked."""
    with closing(database.connect()) as db:
        store.request(db, job_id, anyway)
    make_drafts.start_in_background()


def generate_best(profile):
    """Add the best jobs without a CV and start. Returns how many jobs are waiting now."""
    with closing(database.connect()) as db:
        make_drafts.queue_best_jobs(db, profile)
        waiting = _count(store.all_drafts(db), "waiting")
    if waiting:
        make_drafts.start_in_background()
    return waiting


def stop():
    with closing(database.connect()) as db:
        store.cancel_waiting(db)


def _count(drafts, *states):
    return sum(draft["state"] in states for draft in drafts.values())


def show_progress(drafts):
    """A line that updates itself while CVs are being made."""
    with closing(database.connect()) as db:
        problem = database.get_setting(db, "drafts_problem")
    active = _count(drafts, "waiting", "running")
    if problem and active:
        st.warning(f"{escape(problem)}  \n{active} jobs are still waiting. Click \"Make CVs\" to continue.")
    elif active:
        _progress_line(_count(drafts, "ready", "not_advised", "failed"))


@st.fragment(run_every=5)
def _progress_line(finished_before):
    drafts = load()
    running, waiting = _count(drafts, "running"), _count(drafts, "waiting")
    finished = _count(drafts, "ready", "not_advised", "failed") - finished_before
    text, stop_button, show_button = st.columns([3, 1, 1], vertical_alignment="center")
    if running or waiting:
        text.info(f"⏳ Making CVs: {running} in progress, {waiting} waiting, {max(0, finished)} finished")
    else:
        text.success("All CVs are finished.")
    if waiting and stop_button.button("Stop after this one", key="stop_drafts", width="stretch"):
        stop()
        st.rerun()
    # The page is not redrawn by itself, because that would close an open preview
    if (finished > 0 or not running + waiting) and show_button.button("Show them", key="show_drafts", width="stretch"):
        st.rerun()


def show_button(column, job, draft):
    """The CV button or state of one job."""
    state = draft["state"] if draft else None
    key = f"cv_{job['id']}"
    if state == "running":
        column.caption("⏳ generating CV…")
    elif state == "waiting":
        column.caption("🕒 waiting for CV…")
    elif state == "ready":
        mark = "⚠" if draft["verdict"] != "GREENLIT" or draft["warnings"] else "📄"
        if column.button(f"{mark} CV ready", key=key, width="stretch"):
            show_preview(job, draft)
    elif state == "not_advised":
        if column.button("✋ Not advised", key=key, width="stretch"):
            show_preview(job, draft)
    else:
        if state == "failed":
            column.caption(f"CV failed: {escape(draft['error'] or '')}")
        column.button("Try again" if state == "failed" else "Generate CV", key=key, width="stretch",
                      on_click=generate, args=(job["id"],))


@st.dialog("📄 Application", width="large")
def show_preview(job, draft):
    st.markdown(f"**{escape(job['title'])}** · {escape(job['company'])}")
    st.markdown(f"{VERDICTS[draft['verdict']]} · {draft['match_percent']}% of the main requirements")
    st.markdown(f"**Apply via:** {escape(apply_routes.label(job['route']))}")
    if job["route"] and job["route"]["target"].startswith(("https://", "http://")):
        st.link_button("Open application page ↗", job["route"]["target"])
    for warning in draft["warnings"]:
        st.warning(escape(warning))
    ready = draft["state"] == "ready"
    tabs = st.tabs(["CV", "Letter", "Assessment"] if ready else ["Assessment"])
    if ready:
        _show_pdf(tabs[0], draft["cv_path"], f"cv_pdf_{job['id']}")
        _show_pdf(tabs[1], draft["letter_path"], f"letter_pdf_{job['id']}")
    with tabs[-1]:
        assessment = draft["assessment"]
        st.markdown(escape(assessment["summary"]))
        for title, points in (("Strengths", assessment["strengths"]), ("Gaps", assessment["gaps"])):
            if points:
                st.markdown(f"**{title}**\n" + "\n".join(f"- {escape(point)}" for point in points))
    if st.button("Create it again" if ready else "Generate anyway", key=f"again_{job['id']}"):
        generate(job["id"], anyway=not ready or bool(draft["anyway"]))
        st.rerun()


def _show_pdf(tab, path, key):
    path = Path(path)
    if not path.is_file():
        tab.warning("The file is missing. Please create it again.")
        return
    data = path.read_bytes()
    tab.download_button(f"Download {path.name}", data, path.name, "application/pdf", key=f"load_{key}",
                        on_click="ignore")
    with tab:
        st.pdf(data, height=700, key=key)
