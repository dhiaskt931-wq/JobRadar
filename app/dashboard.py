"""JobRadar dashboard. Start it with:  streamlit run app/dashboard.py"""
import os
import subprocess
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))  # so the project modules are found

import applications
import apply_routes
import database
from app import add_job, apply_view, autopilot_view, draft_view, inbox_view, reminder_view
from app.filters import (PAY, PLACES, WORKING_TIMES, confirmed_jobs, default_jobs, escape, filter_jobs, is_archived,
                         job_label, place, readable, sources)
from collectors import jsearch
from config import load_profile, load_watchlist
from ranking.ranker import format_hours, rank_jobs

PAGE_SIZE = 25
ROUTE_COLORS = {apply_routes.EMAIL: "green", apply_routes.PORTAL: "orange"}  # all others are blue
STATUS_LABELS = {"applied": "applied, waiting", "confirmed": "applied – confirmed"}
STATUS_ICONS = {"new": "🆕", "interested": "👀", "applied": "📨", "interview": "💬", "rejected": "❌",
                "not available": "🚫", "problem": "⚠️", "not interested": "🙅"}
LISTED = [status for status in database.STATUSES if status not in database.ARCHIVED]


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


def show_filters(jobs, hidden, drafts):
    """Draw the sidebar and return the jobs that match it."""
    side = st.sidebar
    side.header("Filters")
    if hidden and side.toggle(f"Include {len(hidden)} full-time internships", key="full_time"):
        jobs = jobs + hidden
    search = side.text_input("Search", placeholder="e.g. Python", key="search")
    min_stars = side.select_slider("Minimum stars", options=[1, 2, 3, 4, 5], value=1, key="min_stars")
    new_only = side.toggle("✨ New since last visit only", key="new_only")
    sports_only = side.toggle("⚽ Football / sports-tech only", key="sports_only")
    if side.toggle("📄 CV ready only", key="cv_only"):
        jobs = [job for job in jobs if drafts.get(job["id"], {}).get("state") == "ready"]
    chosen = {
        "routes": side.multiselect("How to apply", apply_routes.ROUTES, key="routes"),
        "statuses": side.multiselect("Status", LISTED, key="statuses"),
        "places": side.multiselect("Location", PLACES, key="places"),
        "job_types": side.multiselect("Job type", sorted({job_label(job) for job in jobs}), key="job_types"),
        "pay": side.multiselect("Pay", PAY, key="pay"),
        "working_times": side.multiselect("Part-time / full-time", WORKING_TIMES, key="working_times"),
        "sources": side.multiselect("Source", sorted({s for job in jobs for s in sources(job)}), key="sources"),
    }
    side.caption("An empty filter shows everything. Without a status, only jobs you have not applied to.")
    shown = default_jobs(jobs, chosen["statuses"])
    put_away = sum(not is_archived(job) for job in jobs) - len(shown)
    return filter_jobs(shown, min_stars, search, sports_only, new_only, **chosen), put_away


def show_job(job, draft, log, limit, confirmed=frozenset()):
    with st.container(border=True):
        left, right = st.columns([4, 1], vertical_alignment="top")
        badge = ("✨ NEW " if job["is_new"] else "") + ("⚽ " if job["sports"] else "")
        left.markdown(f":orange[{'★' * job['stars']}]:gray[{'☆' * (5 - job['stars'])}] "
                      f"**{badge}{escape(job['title'])}**")
        facts = [job["company"], "NOT IN BERLIN" if place(job) == "Outside Berlin" else "",
                 job["location"], job["work_mode"] if job["work_mode"] != "unknown" else "",
                 job_label(job), job["working_time"] or "hours not stated", job["pay"] or job["paid"]]
        left.markdown(escape(" · ".join(f for f in facts if f and f != "unknown")))
        left.caption(f"Why: {escape(job['reason'])}")
        color = ROUTE_COLORS.get(job["route"]["route"], "blue") if job["route"] else "gray"
        left.markdown(f":{color}-badge[Apply via: {escape(apply_routes.label(job['route']))}]")

        key = f"status_{job['id']}"
        if key not in st.session_state:
            st.session_state[key] = job["status"]
        def status_label(status):
            name = "confirmed" if status == "applied" and job["id"] in confirmed else status
            return f"{STATUS_ICONS[status]} {STATUS_LABELS.get(name, name)}"
        right.selectbox("Status", database.STATUSES, key=key, on_change=save_status, args=(job["id"],),
                        format_func=status_label,
                        label_visibility="collapsed")
        if job["url"].startswith(("https://", "http://")):
            right.link_button("Open job ↗", job["url"], width="stretch")
        draft_view.show_button(right, job, draft)
        apply_view.show_button(right, job, draft, log, limit)

        with left.expander("Details"):
            show_details(job)


def show_details(job):
    details = {
        "Field": job["field"], "Hours": format_hours(job["hours"]) if job["hours"] else "",
        "Start": job["start_date"], "Duration": job["duration"],
        "German needed": job["german"], "Ad language": "English" if job["english"] else "German",
        "Posted": job["posted_at"], "Last seen": job["last_seen"][:10], "Source": job["sources"],
        "Apply via": apply_routes.label(job["route"]), "Contact": job["route"]["contact"] if job["route"] else "",
    }
    st.markdown("  \n".join(f"**{name}:** {escape(value or 'not stated')}" for name, value in details.items()))
    st.divider()
    st.markdown(readable(job["description"]) or "No description available.")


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
    drafts = draft_view.load()
    show_collect_button(jobs, last_collected, profile)
    draft_view.show_progress(drafts)
    add_job.show(profile, jobs)
    log = apply_view.load()
    apply_view.show_list(log)
    apply_view.show_gmail()
    autopilot_view.show(profile["drafts"]["max_per_run"])
    replies = inbox_view.load()
    inbox_view.show(replies)
    reminder_view.show(profile["applications"]["follow_up_days"])
    if not jobs and not hidden:
        st.info("No jobs yet. Click the button above to collect some.")
        return

    # Hidden jobs only count once you have given them a status
    counts = Counter(job["status"] for job in jobs + [job for job in hidden if job["status"] != "new"])
    for column, status in zip(st.columns(len(LISTED) + 1), LISTED):
        column.metric(f"{STATUS_ICONS[status]} {STATUS_LABELS.get(status, status)}", counts[status])
    st.columns(len(LISTED) + 1)[-1].metric("🗄️ archived", sum(counts[status] for status in database.ARCHIVED))

    shown, put_away = show_filters(jobs, hidden, drafts)
    with st.sidebar.expander("Career pages to check yourself"):
        for link in profile["watchlist"]["links"]:
            st.markdown(f"[{escape(link['name'])}]({link['url']})")

    st.subheader(f"{len(shown)} jobs")
    if put_away:
        st.caption(f"{put_away} jobs you applied to, were invited for or were rejected from are not in this list. "
                   "Choose them under \"Status\" in the sidebar.")
    if not shown:
        st.info("No job matches these filters.")
    limit = st.session_state.setdefault("limit", PAGE_SIZE)
    for job in shown[:limit]:
        show_job(job, drafts.get(job["id"]), log, profile["applications"]["daily_limit"], confirmed_jobs(replies))
    if len(shown) > limit and st.button(f"Show more ({len(shown) - limit} left)"):
        st.session_state["limit"] += PAGE_SIZE
        st.rerun()
    show_archive([job for job in jobs + hidden if is_archived(job)])


def show_archive(jobs):
    """Jobs that are gone, have a problem, or that you skipped. Change the status to bring one back."""
    with st.expander(f"🗄️ Archived ({len(jobs)})"):
        if not jobs:
            st.caption("Nothing here. Choose \"not available\", \"problem\" or \"not interested\" as the status of a job "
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


main()
