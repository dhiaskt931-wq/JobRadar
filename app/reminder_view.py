"""Applications that have waited too long for an answer."""
from contextlib import closing

import streamlit as st

import database
import gmail
import reminders
from app.filters import escape
from config import load_applicant


def show(days):
    with closing(database.connect()) as db:
        waiting = reminders.due(db, days)
        addresses = {entry["job_id"]: reminders.address(db, entry["job_id"]) for entry in waiting}
    if not waiting:
        return
    try:
        applicant = load_applicant()
    except ValueError as error:
        st.error(escape(str(error)))
        return
    with st.expander(f"⏳ No answer for {days} days or more ({len(waiting)})", expanded=True):
        for entry in waiting:
            _show_entry(entry, addresses[entry["job_id"]], applicant)


def _show_entry(entry, to, applicant):
    number = entry["job_id"]
    with st.container(border=True):
        left, right = st.columns([4, 1])
        left.markdown(f"**{escape(entry['company'])}** · {escape(entry['title'])}")
        asked = f" · you already asked on {_day(entry['followed_up_at'])}" if entry["followed_up_at"] else ""
        left.caption(f"Applied on {_day(entry['applied_at'])} · {entry['days']} days without news{asked}")
        subject, body = reminders.text(entry, applicant)
        with left.expander("Follow-up email"):
            st.caption("To")
            if to:
                st.code(to, language=None)
            else:
                st.markdown("No address is known. Look for a contact in the job ad or on the company's website.")
            st.caption("Subject")
            st.code(subject, language=None, wrap_lines=True)
            st.caption("Text")
            st.code(body, language=None, wrap_lines=True)
        right.link_button("Write in Gmail ↗", reminders.gmail_link(gmail.connected() or applicant["email"], to, subject, body),
                          type="primary", width="stretch")
        if right.button("✓ I asked", key=f"asked_{number}", width="stretch", help="Reminds you again if nobody answers"):
            _save(reminders.followed_up, number)
        if right.button("Stop waiting", key=f"close_{number}", width="stretch", help="Sets the status to rejected"):
            _save(reminders.close, number)


def _day(moment):
    year, month, day = moment[:10].split("-")
    return f"{day}.{month}.{year}"


def _save(action, job_id):
    with closing(database.connect()) as db:
        action(db, job_id)
    st.session_state.pop(f"status_{job_id}", None)  # redraw the job with its new status
    st.rerun()
