"""The "Add a job by hand" form: paste a link, save the job, make the CV and letter.

If the page states everything clearly, one click is enough. Otherwise the user
checks the fields first, so that no CV is made from wrong data.
"""
from contextlib import closing

import requests
import streamlit as st

import apply_routes
import database
from app import draft_view
from app.filters import escape
from collectors import manual, page

WORK_MODES = ["on-site", "hybrid", "remote", "unknown"]
WORKING_TIMES = ["", "part-time", "full-time", "part-time/full-time"]
MESSAGES = {
    "new": "Added",
    "duplicate": "JobRadar already had this job from another source, so both were combined",
    "updated": "You had already added this link, so the job was corrected",
    "known": "JobRadar already has this job. Nothing was changed",
}


def show(profile, jobs):
    if "added" in st.session_state:
        _show_result(*st.session_state.pop("added"), jobs)
    with st.expander("➕ Add a job by hand (LinkedIn, StepStone, ...)", expanded="draft" in st.session_state):
        if "draft" in st.session_state:
            _check_step(profile)
        else:
            _paste_step(profile)


def _show_result(job_id, result, making_cv, expired, jobs):
    job = next((job for job in jobs if job["id"] == job_id), None)
    text = MESSAGES[result]
    if job:
        text += f": {'★' * job['stars']} {escape(job['title'])}  \n{escape(job['reason'])}"
    if making_cv:
        text += "  \n📄 The CV and the letter are being made. This takes about a minute."
    st.success(text)
    if expired:
        st.warning("The page says that the application deadline is over. Please check it.")


def _paste_step(profile):
    with st.form("paste"):
        url = st.text_input("Link to the job", placeholder="https://...")
        text = st.text_area("Job text (needed for LinkedIn and pages with a login)", height=160,
                            placeholder="Copy everything from the job title to the end of the ad")
        make_cv = st.checkbox("Make the CV and the letter", value=True)
        st.caption("Without a text, JobRadar opens the link once and reads the page. It never opens LinkedIn.")
        if not st.form_submit_button("Add job", type="primary"):
            return
    try:
        url = manual.clean_url(url)
    except ValueError as error:
        st.error(str(error))
        return
    draft = {"url": url, "make_cv": make_cv, "expired": False}
    if text.strip():
        if len(text.strip()) < 50:
            st.error("Please paste the whole job text. The ranking needs it.")
            return
        draft.update(text=text, guess=manual.read_ad(url, text, profile))
    else:
        try:
            with st.spinner("Reading the page..."):
                found = page.read_page(url)
        except page.PageError as error:
            st.error(str(error))
            return
        draft.update(text=found["description"], guess=manual.values_from_page(url, found, profile),
                     expired=found["expired"])
        if found["complete"]:
            _save(profile, draft, draft["guess"], "interested")
    st.session_state["draft"] = draft
    st.rerun()


def _check_step(profile):
    draft = st.session_state["draft"]
    guess = draft["guess"]
    fields = [*profile["fields"], "loose fit", "other"]
    st.markdown("**Is this right?** Please correct anything that is wrong or empty.")
    with st.form("check"):
        values = {"title": st.text_input("Job title *", guess["title"]),
                  "company": st.text_input("Company *", guess["company"])}
        left, right = st.columns(2)
        values["location"] = left.text_input("City", guess["location"])
        values["work_mode"] = right.selectbox("Work mode", WORK_MODES, WORK_MODES.index(guess["work_mode"]))
        values["job_type"] = left.selectbox("Job type", profile["job_types"],
                                            profile["job_types"].index(guess["job_type"]))
        values["field"] = right.selectbox("Field", fields, fields.index(guess["field"]))
        values["working_time"] = left.selectbox(
            "Part-time / full-time", WORKING_TIMES, WORKING_TIMES.index(guess["working_time"]),
            format_func=lambda time: time or "read it from the text")
        status = right.selectbox("Status", database.STATUSES, database.STATUSES.index("interested"))
        save, cancel = st.columns(2)
        saved = save.form_submit_button("Save job", type="primary", width="stretch")
        cancelled = cancel.form_submit_button("Cancel", width="stretch")
    if cancelled:
        del st.session_state["draft"]
        st.rerun()
    if not saved:
        return
    if not values["title"].strip() or not values["company"].strip():
        st.error("Please fill in the job title and the company.")
        return

    _save(profile, draft, values, status)


def _save(profile, draft, values, status):
    """Store the job, start the CV if wanted, and draw the page again."""
    job = manual.build_job(draft["url"], draft["text"], values, profile)
    with closing(database.connect()) as db:
        job_id, result = database.add_manual_job(db, job)
        current = db.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()["status"]
        if current == "new":  # never overwrite progress, e.g. "applied"
            database.set_status(db, job_id, status)
            st.session_state.pop(f"status_{job_id}", None)  # redraw the job with its new status
        try:
            with st.spinner("Checking how to apply..."):
                apply_routes.check_job(db, job_id)
        except (requests.RequestException, ValueError):
            pass  # the next collection tries again
    making_cv = draft["make_cv"] and current in ("new", "interested") and _needs_cv(job_id, result)
    if making_cv:
        draft_view.generate(job_id)
    st.session_state.pop("draft", None)
    st.session_state["added"] = (job_id, result, making_cv, draft["expired"])
    st.rerun()


def _needs_cv(job_id, result):
    """True if there is no CV yet, or if the job was corrected. A finished CV is not made twice."""
    draft = draft_view.load().get(job_id)
    return not draft or draft["state"] == "failed" or (result == "updated" and draft["state"] != "running")
