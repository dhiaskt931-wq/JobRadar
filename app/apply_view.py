"""The "Apply" window (application kit) and the list of applications."""
import os
from contextlib import closing
from pathlib import Path

import streamlit as st

import applications
import apply_routes
import database
import form_filler
from app.filters import escape
from config import cv_builder_path, load_applicant
from drafts import pdfs


def load():
    with closing(database.connect()) as db:
        return applications.all_applications(db)


def show_button(column, job, draft, log, limit):
    entry = log.get(job["id"])
    if entry:
        if column.button(f"✓ Applied {_day(entry)}", key=f"apply_{job['id']}", width="stretch"):
            _show_entry(job, entry)
    elif draft and draft["state"] == "ready" and job["status"] in ("new", "interested"):
        if column.button("📨 Apply", key=f"apply_{job['id']}", type="primary", width="stretch"):
            _show_kit(job, draft, log, limit)


def show_list(log):
    if log:
        with st.expander(f"📋 My applications ({len(log)})"):
            st.dataframe([{"Date": entry["applied_at"][:10], "Job": entry["title"], "Company": entry["company"],
                           "Route": entry["route"], "Files": ", ".join(Path(file).name for file in entry["files"])}
                          for entry in log.values()], hide_index=True)


def _day(entry):
    year, month, day = entry["applied_at"][:10].split("-")
    return f"{day}.{month}.{year}"


@st.dialog("✓ Application sent", width="medium")
def _show_entry(job, entry):
    st.markdown(f"**{escape(entry['title'])}** · {escape(entry['company'])}  \n"
                f"{_day(entry)}, {entry['applied_at'][11:16]} · {escape(entry['route'])}")
    for file in map(Path, entry["files"]):
        if file.is_file():
            st.download_button(f"Download {file.name}", file.read_bytes(), file.name, key=f"sent_{job['id']}_{file.name}",
                               on_click="ignore")
    if st.button("This was a mistake: I did not apply", key=f"undo_{job['id']}"):
        with closing(database.connect()) as db:
            applications.remove(db, job["id"])
        st.session_state.pop(f"status_{job['id']}", None)
        st.rerun()


@st.dialog("📨 Apply", width="large")
def _show_kit(job, draft, log, limit):
    st.markdown(f"**{escape(job['title'])}** · {escape(job['company'])}")
    today = applications.sent_today(log)
    if today >= limit:
        st.error(f"You have reached your daily limit of {limit} applications. Continue tomorrow, or change "
                 "`daily_limit` in profile.yaml.")
        return
    same, others = applications.earlier_applications(job, log)
    if same:
        st.error(f"You already applied for this role at this company on {_day(same[0])}. Please do not apply twice.")
        return
    for entry in others:
        st.info(f"You also applied to this company on {_day(entry)}: {escape(entry['title'])}")
    try:
        applicant = load_applicant()
    except ValueError as error:
        st.error(str(error))
        return
    german = draft["language"] == "de"

    st.markdown("**1. Check your documents**")
    for warning in draft["warnings"]:
        st.warning(escape(warning))
    _show_files(job, draft)
    extra = applications.requested_documents(job["description"])
    if extra:
        st.info("This ad also mentions: " + escape(", ".join(extra)) + ". Add it yourself if it is required.")

    st.markdown("**2. Send your application**")
    _show_route(job, applicant, german)
    with st.expander("Answers for the form (click the copy symbol)", expanded=True):
        left, right = st.columns(2)
        for number, (question, answer) in enumerate(applications.form_answers(job, applicant, german)):
            column = right if number % 2 else left
            column.caption(question)
            column.code(answer, language=None, wrap_lines=True)
    letter = _letter(job)
    if letter:
        with st.expander("Cover letter as text"):
            st.code(letter, language=None, wrap_lines=True)

    st.markdown("**3. Save it**")
    st.caption(f"Click this only after you have sent the application. Today: {today} of {limit}.")
    if st.button("✓ I applied", key=f"applied_{job['id']}", type="primary"):
        with closing(database.connect()) as db:
            applications.record(db, job, job["route"], [draft["cv_path"], draft["letter_path"]])
        st.session_state.pop(f"status_{job['id']}", None)  # redraw the job with its new status
        st.rerun()


def _show_files(job, draft):
    cv, letter = Path(draft["cv_path"]), Path(draft["letter_path"])
    if not cv.is_file() or not letter.is_file():
        st.error("The CV or the letter is missing. Please create them again.")
        return
    columns = st.columns(3)
    for column, name, file in zip(columns, ("CV", "letter"), (cv, letter)):
        column.download_button(f"Download {name}", file.read_bytes(), file.name, "application/pdf",
                               key=f"kit_{name}_{job['id']}", on_click="ignore", width="stretch")
    if columns[2].button("Open folder", key=f"folder_{job['id']}", width="stretch"):
        os.startfile(cv.parent)


def _show_route(job, applicant, german):
    route = job["route"]
    st.markdown(f"Apply via: **{escape(apply_routes.label(route))}**")
    if route and route["route"] == apply_routes.EMAIL:
        subject, text = applications.email_text(job, applicant, german)
        for question, answer in (("To", route["email"]), ("Subject", subject), ("Text", text)):
            st.caption(question)
            st.code(answer, language=None, wrap_lines=True)
        st.caption("Attach both PDFs.")
        return
    target = route["target"] if route else job["url"]
    if not target.startswith(("https://", "http://")):
        return
    can_fill = form_filler.supported(target)
    if can_fill:
        _show_filler(job)
    st.link_button("Open the application page ↗", target, type="secondary" if can_fill else "primary")


def _show_filler(job):
    st.caption("JobRadar opens the form in a browser window, fills it in and attaches your CV and letter. "
               "It never sends the form: you check it and click send. Some websites upload the PDFs as soon as "
               "they are attached, so check your documents first.")
    result = None
    if st.button("🖊️ Fill in the form for me", key=f"fill_{job['id']}", type="primary"):
        with st.spinner("Opening the browser and filling in the form..."):
            result = form_filler.start(job["id"])
    if not result:
        return
    if "error" in result:
        st.error(escape(result["error"]))
        return
    st.success("The form is filled in. Check it in the browser window and send it there.")
    if result["missing"]:
        st.warning("Please answer these yourself: " + escape(", ".join(result["missing"])))


def _letter(job):
    try:
        return pdfs.letter_text(job, cv_builder_path())
    except (OSError, ValueError, KeyError):
        return ""
