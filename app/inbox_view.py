"""Replies to applications: the check for new ones, the list and the notification."""
from contextlib import closing
from datetime import datetime, timedelta

import streamlit as st

import database
import gmail
import inbox
from app.filters import escape

EVERY = timedelta(minutes=10)
ICONS = {inbox.CONFIRMATION: "✅", inbox.REJECTION: "❌", inbox.INTERVIEW: "🎉", inbox.QUESTION: "❓", inbox.OTHER: "✉️"}
LABELS = {inbox.CONFIRMATION: "confirmation", inbox.REJECTION: "rejection", inbox.INTERVIEW: "interview",
          inbox.QUESTION: "question for you", inbox.OTHER: "other"}


def load():
    with closing(database.connect()) as db:
        return inbox.all_replies(db)


@st.fragment(run_every=EVERY)
def watch():
    """Check when the page opens and then every 10 minutes while it stays open."""
    if not gmail.can_read():
        return
    with closing(database.connect()) as db:
        last = max(database.get_setting(db, "inbox_checked") or "", st.session_state.get("inbox_tried", ""))
    if last and datetime.now() - datetime.fromisoformat(last) < EVERY - timedelta(seconds=5):
        return
    if check():
        st.rerun()


def check():
    """Returns the new replies. Problems are shown, but never stop the dashboard."""
    st.session_state["inbox_tried"] = datetime.now().isoformat(timespec="seconds")
    try:
        with st.spinner("Checking Gmail for replies..."):
            new = inbox.check()
    except gmail.GmailError as error:
        st.warning(f"Replies could not be checked. {escape(str(error))}")
        return []
    inbox.notify(new)
    for reply in new:
        st.session_state.pop(f"status_{reply['job_id']}", None)  # redraw the job with its new status
    return new


def show(replies):
    if not gmail.can_read():
        return
    unread = sum(not reply["seen"] for reply in replies)
    with st.expander(f"📬 Replies ({len(replies)})" + (f" · {unread} new" if unread else ""), expanded=bool(unread)):
        if st.button("Check for replies now", key="check_inbox"):
            if check():
                st.rerun()
            st.caption("The check is finished.")
        if not replies:
            st.caption("No replies yet. JobRadar only looks for emails that mention a company you applied to.")
        for reply in replies:
            _show_reply(reply)


def _show_reply(reply):
    with st.container(border=True):
        left, right = st.columns([4, 1])
        day = datetime.fromisoformat(reply["received_at"]).strftime("%d.%m.%Y %H:%M")
        left.markdown(f"{'' if reply['seen'] else '🔵 '}{ICONS[reply['kind']]} **{LABELS[reply['kind']].capitalize()}** · "
                      f"**{escape(reply['company'])}** · {escape(reply['title'])}")
        left.caption(escape(f"{day} · {reply['sender']} · {reply['subject']}"))
        if not reply["certain"]:
            left.warning("JobRadar is not sure about this email, so the status was not changed. Please choose what it is.")
        with left.expander("Read"):
            st.text(reply["text"] or "(no text)")  # shown exactly as written, links are not clickable
        right.link_button("Open in Gmail ↗", f"https://mail.google.com/mail/?authuser={gmail.connected()}"
                                             f"#all/{reply['thread_id']}", width="stretch")
        if not reply["seen"] and right.button("✓ Done", key=f"seen_{reply['message_id']}", width="stretch"):
            with closing(database.connect()) as db:
                inbox.mark_seen(db, reply["message_id"])
            st.rerun()
        chosen = right.selectbox("What is it?", inbox.KINDS, index=inbox.KINDS.index(reply["kind"]),
                                 key=f"kind_{reply['message_id']}", format_func=LABELS.get)
        if (chosen != reply["kind"] or not reply["certain"]) and right.button(
                "Save", key=f"correct_{reply['message_id']}", type="primary", width="stretch"):
            with closing(database.connect()) as db:
                inbox.correct(db, reply["message_id"], chosen)
            st.session_state.pop(f"status_{reply['job_id']}", None)
            st.rerun()
