"""JobRadar dashboard. Start it with:  streamlit run app/dashboard.py"""
import os
import subprocess
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))  # so the project modules are found

import applications
import apply_routes
import database
from app import add_job, apply_view, autopilot_view, draft_view, inbox_view, reminder_view
from app.filters import (PAY, PLACES, VIEWS, WORKING_TIMES, confirmed_jobs, escape, filter_jobs, job_label, place,
                         readable, sort_into_views, sources, waiting_important)
from collectors import jsearch
from config import load_profile, load_watchlist
from ranking.ranker import format_hours, rank_jobs

PAGE_SIZE = 25
ROUTE_COLORS = {apply_routes.EMAIL: "green", apply_routes.PORTAL: "orange"}  # all others are blue
STATUS_LABELS = {"applied": "applied, waiting", "confirmed": "applied – confirmed"}
STATUS_ICONS = {"new": "🆕", "interested": "👀", "applied": "📨", "interview": "💬", "rejected": "❌",
                "not available": "🚫", "problem": "⚠️", "not interested": "🙅"}
LISTED = [status for status in database.STATUSES if status not in database.ARCHIVED]
# One colour per status, everywhere on the page
STATUS_COLORS = {"new": "blue", "interested": "violet", "applied": "orange", "confirmed": "green", "interview": "green",
                 "rejected": "red", **{status: "gray" for status in database.ARCHIVED}}
EMPTY = {
    "open": "🎉 Nothing left to look at. Click \"Collect new jobs\" or check back tomorrow.",
    "today": "No new jobs today yet. The autopilot or \"Collect new jobs\" brings new ones.",
    "ready": "No CV is ready yet. Open a job and click \"Generate CV\", or \"Make CVs\" for the best ones.",
    "applied": "You have not applied anywhere yet. Open \"Ready to apply\" to start.",
    "replies": "No interview invitations or questions yet. Good luck!",
    "all": "No job matches these filters.",
}


def load_jobs(profile):
    with closing(database.connect()) as db:
        last_visit = database.track_visit(db)
        last_collected = database.get_setting(db, "last_collected")
        jobs, hidden = rank_jobs(database.all_jobs(db), profile)
        routes = apply_routes.all_routes(db)
    for job in jobs + hidden:
        job["is_new"] = job["first_seen"] > last_visit
        job["route"] = routes.get(job["id"])
    return jobs, hidden, last_collected


def collect_jobs(profile):
    """Run collect.py and remember its report for the next page draw."""
    with st.spinner("Collecting new jobs. This takes 1-2 minutes, please keep this page open..."):
        try:
            result = subprocess.run([sys.executable, "collect.py", "--quiet"], cwd=ROOT, timeout=900,
                                    capture_output=True, encoding="utf-8", errors="replace",
                                    env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            report = (result.returncode == 0, (result.stdout + result.stderr).strip())
        except subprocess.TimeoutExpired:
            report = (False, "Collecting took too long and was stopped.")
    if profile["drafts"]["automatic"]:
        draft_view.generate_best(profile)
    st.session_state["report"] = report
    st.rerun()


def show_collect_button(jobs, last, profile):
    left, middle, right = st.columns([1, 1, 2], vertical_alignment="center")
    if left.button("🔄 Collect new jobs", key="collect", type="primary", width="stretch"):
        collect_jobs(profile)
    settings = profile["drafts"]
    if middle.button("📄 Make CVs", key="make_cvs", width="stretch",
                     help=f"For the best jobs without a CV: at least {settings['min_stars']} stars, "
                          f"at most {settings['max_per_run']} at once"):
        if draft_view.generate_best(profile):
            st.rerun()
        st.toast("No more jobs with enough stars are missing a CV")
    with closing(database.connect()) as db:
        requests_used = jsearch.usage_text(db, profile["jsearch"]["monthly_limit"])
    if last:
        right.caption(f"Last collected: {last[:16].replace('T', ' ')} · "
                      f"✨ {sum(job['is_new'] for job in jobs)} new since your last visit"
                      + (f"  \n{requests_used}" if requests_used else ""))
    if "report" in st.session_state:
        worked, text = st.session_state.pop("report")
        (st.success if worked else st.warning)(
            "Finished collecting." if worked else "Finished, but something went wrong. See the report.")
        with st.expander("Report", expanded=not worked):
            st.code(text, language=None)


def save_status(job_id):
    """Runs when a status is changed, before the page is drawn again."""
    status = st.session_state[f"status_{job_id}"]
    with closing(database.connect()) as db:
        if status == "applied":  # also keep the log complete if the status is set by hand
            job = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            applications.record(db, dict(job), apply_routes.all_routes(db).get(job_id))
        database.set_status(db, job_id, status)
    st.toast(f"Saved: {status}" + (". It is now under 🗄️ Archived" if status in database.ARCHIVED else "")
             + (", where you can write what is wrong." if status == "problem" else ""), icon=STATUS_ICONS[status])


def save_note(job_id):
    with closing(database.connect()) as db:
        database.set_note(db, job_id, st.session_state[f"note_{job_id}"])
    st.toast("Note saved", icon="📝")


def show_summary(views, replies, log, limit):
    """Four numbers at the top: what needs you today."""
    columns = st.columns(4)
    important = len(waiting_important(replies))
    columns[0].metric("✨ New since your last visit", sum(job["is_new"] for job in views["open"]), border=True)
    columns[1].metric("📄 Ready to apply", len(views["ready"]), border=True)
    columns[2].metric("📨 Applied today", f"{applications.sent_today(log)} of {limit}", border=True)
    columns[3].metric("🔴 Important replies" if important else "📬 Important replies", important, border=True,
                      help="Interview invitations, questions, and emails JobRadar is not sure about. "
                           "Confirmations are not counted.")


def show_filters(jobs, hidden):
    """Draw the sidebar. Returns (jobs, a function that filters a list of jobs)."""
    side = st.sidebar
    side.header("Filters")
    search = side.text_input("Search", placeholder="e.g. Python", key="search")
    min_stars = side.select_slider("Minimum stars", options=[1, 2, 3, 4, 5], value=1, key="min_stars")
    sports_only = side.toggle("⚽ Football / sports-tech only", key="sports_only")
    job_types = side.multiselect("Job type", sorted({job_label(job) for job in jobs + hidden}), key="job_types")
    with side.expander("More filters"):
        if hidden and st.toggle(f"Include {len(hidden)} full-time internships", key="full_time"):
            jobs = jobs + hidden
        new_only = st.toggle("✨ New since last visit only", key="new_only")
        chosen = {
            "routes": st.multiselect("How to apply", apply_routes.ROUTES, key="routes"),
            "statuses": st.multiselect("Status (in \"All jobs\")", LISTED, key="statuses"),
            "places": st.multiselect("Location", PLACES, key="places"),
            "pay": st.multiselect("Pay", PAY, key="pay"),
            "working_times": st.multiselect("Part-time / full-time", WORKING_TIMES, key="working_times"),
            "sources": st.multiselect("Source", sorted({s for job in jobs for s in sources(job)}), key="sources"),
        }
        st.caption("An empty filter shows everything.")

    def apply(view_jobs, view):
        wanted = {**chosen, "job_types": job_types, "statuses": chosen["statuses"] if view == "all" else []}
        return filter_jobs(view_jobs, min_stars, search, sports_only, new_only, **wanted)
    return jobs, apply


def show_tools(profile):
    """Settings that are needed rarely, at the bottom of the sidebar."""
    with st.sidebar:
        st.divider()
        st.subheader("Tools")
        apply_view.show_gmail()
        autopilot_view.show(profile["drafts"]["max_per_run"])
        with st.expander("⚽ Career pages to check yourself"):
            for link in profile["watchlist"]["links"]:
                st.markdown(f"[{escape(link['name'])}]({link['url']})")


def choose_view(counts, important):
    def label(view):
        mark = " 🔴" if view == "replies" and important else ""
        return f"{VIEWS[view]} ({counts[view]}){mark}"
    view = st.segmented_control("Show", list(VIEWS), format_func=label, key="view", default="open",
                                label_visibility="collapsed")
    return view or "open"  # clicking the chosen view again would leave nothing chosen


def show_jobs(view, jobs, drafts, log, limit, confirmed):
    if not jobs:
        st.info(EMPTY.get(view, "Nothing here."))
        return
    shown = st.session_state.setdefault(f"limit_{view}", PAGE_SIZE)
    for job in jobs[:shown]:
        show_job(job, drafts.get(job["id"]), log, limit, confirmed)
    if len(jobs) > shown and st.button(f"Show more ({len(jobs) - shown} left)", key=f"more_{view}"):
        st.session_state[f"limit_{view}"] += PAGE_SIZE
        st.rerun()


def status_name(job, confirmed):
    return "confirmed" if job["status"] == "applied" and job["id"] in confirmed else job["status"]


def badges(job, confirmed):
    status = status_name(job, confirmed)
    items = [f":{STATUS_COLORS[status]}-badge[{STATUS_ICONS[job['status']]} {escape(STATUS_LABELS.get(status, status))}]",
             f":violet-badge[{escape(job_label(job))}]"]
    if job["work_mode"] in ("remote", "hybrid"):
        items.append(f":blue-badge[{job['work_mode']}]")
    if job["sports"]:
        items.append(":orange-badge[⚽ football]")
    color = ROUTE_COLORS.get(job["route"]["route"], "blue") if job["route"] else "gray"
    items.append(f":{color}-badge[Apply via: {escape(apply_routes.label(job['route']))}]")
    items += [f":gray-badge[{escape(source)}]" for source in sources(job)[:2]]
    return " ".join(items)


def show_job(job, draft, log, limit, confirmed=frozenset()):
    """A compact card: stars, title, company, place and badges. Everything else is in "Details"."""
    with st.container(border=True):
        left, right = st.columns([3, 1], vertical_alignment="top")
        new = "✨ NEW " if job["is_new"] else ""
        left.markdown(f":orange[{'★' * job['stars']}]:gray[{'☆' * (5 - job['stars'])}] **{new}{escape(job['title'])}**")
        place_text = [job["company"], job["location"], "NOT IN BERLIN" if place(job) == "Outside Berlin" else ""]
        left.markdown(escape(" · ".join(part for part in place_text if part)))
        left.markdown(badges(job, confirmed))

        key = f"status_{job['id']}"
        if key not in st.session_state:
            st.session_state[key] = job["status"]

        def status_label(status):
            name = "confirmed" if status == "applied" and job["id"] in confirmed else status
            return f"{STATUS_ICONS[status]} {STATUS_LABELS.get(name, name)}"
        right.selectbox("Status", database.STATUSES, key=key, on_change=save_status, args=(job["id"],),
                        format_func=status_label, label_visibility="collapsed")
        apply_view.show_button(right, job, draft, log, limit)
        draft_view.show_button(right, job, draft)
        if job["url"].startswith(("https://", "http://")):
            right.link_button("Open job ↗", job["url"], width="stretch")

        with left.expander("Details"):
            show_details(job)


def show_details(job):
    st.caption(f"Why {job['stars']} stars: {escape(job['reason'])}")
    details = {
        "Hours": job["working_time"] or "not stated", "Pay": job["pay"] or job["paid"],
        "Field": job["field"], "Hours": format_hours(job["hours"]) if job["hours"] else "",
        "Start": job["start_date"], "Duration": job["duration"],
        "German needed": job["german"], "Ad language": "English" if job["english"] else "German",
        "Posted": job["posted_at"], "Last seen": job["last_seen"][:10], "Source": job["sources"],
        "Apply via": apply_routes.label(job["route"]), "Contact": job["route"]["contact"] if job["route"] else "",
    }
    st.markdown("  \n".join(f"**{name}:** {escape(value or 'not stated')}" for name, value in details.items()))
    st.divider()
    st.markdown(readable(job["description"]) or "No description available.")


def show_archive(jobs):
    """Jobs that are gone, have a problem, or that you skipped. Change the status to bring one back."""
    if not jobs:
        st.info("Nothing here. Choose \"not available\", \"problem\" or \"not interested\" as the status of a job "
                "to move it here.")
    for job in jobs:
        with st.container(border=True):
            left, right = st.columns([4, 1], vertical_alignment="center")
            left.markdown(f"**{escape(job['title'])}** · {escape(job['company'])}")
            if job["status"] == "problem":
                key = f"note_{job['id']}"
                st.session_state.setdefault(key, job["status_note"])
                left.text_input("What is wrong? (optional)", key=key, on_change=save_note, args=(job["id"],),
                                max_chars=300, placeholder="e.g. the link is broken, the pay is wrong")
            elif job["status_note"]:
                left.caption(f"Note: {escape(job['status_note'])}")
            if job["url"].startswith(("https://", "http://")):
                left.markdown(f"[Open job ↗]({job['url']})")
            key = f"status_{job['id']}"
            st.session_state.setdefault(key, job["status"])
            right.selectbox("Status", database.STATUSES, key=key, on_change=save_status, args=(job["id"],),
                            format_func=lambda status: f"{STATUS_ICONS[status]} {status}",
                            help="Choose another status to bring the job back")


def main():
    st.set_page_config(page_title="JobRadar", page_icon="📡", layout="wide")
    st.title("📡 JobRadar")
    try:
        profile = load_profile()
        profile["watchlist"] = load_watchlist()
    except ValueError as error:
        st.error(f"Problem in your settings: {error}")
        return

    inbox_view.watch()
    jobs, hidden, last_collected = load_jobs(profile)
    hidden = [job for job in hidden if job["hidden"] == "full-time"]
    drafts, log, replies = draft_view.load(), apply_view.load(), inbox_view.load()
    limit, confirmed = profile["applications"]["daily_limit"], confirmed_jobs(replies)
    show_collect_button(jobs, last_collected, profile)
    apply_view.show_email_result()
    draft_view.show_progress(drafts)
    jobs, apply = show_filters(jobs, hidden)
    show_tools(profile)
    views = sort_into_views(jobs, drafts, date.today().isoformat())
    show_summary(views, replies, log, limit)
    add_job.show(profile, jobs)
    if not jobs and not hidden:
        st.info("No jobs yet. Click the button above to collect some.")
        return

    # Archived jobs and hidden full-time internships with a status belong in their views too
    archived = [job for job in hidden if job["status"] in database.ARCHIVED and job not in jobs]
    views["archived"] += archived
    shown = {view: apply(view_jobs, view) for view, view_jobs in views.items() if view != "archived"}
    shown["archived"] = views["archived"]
    view = choose_view({name: len(view_jobs) for name, view_jobs in shown.items()}, len(waiting_important(replies)))

    if view == "applied":
        reminder_view.show(profile["applications"]["follow_up_days"])
        apply_view.show_list(log)
    if view == "replies":
        inbox_view.show(replies)
        st.subheader(f"💬 Interviews ({len(shown['replies'])})")
    if view == "archived":
        show_archive(shown["archived"])
        return
    show_jobs(view, shown[view], drafts, log, limit, confirmed)
    if view == "applied" and shown["rejected"]:
        with st.expander(f"❌ Rejected ({len(shown['rejected'])})"):
            show_jobs("rejected", shown["rejected"], drafts, log, limit, confirmed)


main()
