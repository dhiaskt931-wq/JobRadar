"""Filter logic and text helpers for the dashboard (no Streamlit in here)."""
import re

WORKING_TIMES = ["part-time", "full-time", "not stated"]
PLACES = ["Berlin", "Remote", "Outside Berlin"]
PAY = ["paid", "unpaid", "not stated"]
OPEN = ("new", "interested")  # jobs you have not acted on yet
IMPORTANT = ("interview", "question")


def job_label(job):
    return "Pflichtpraktikum only" if job["only_mandatory"] else job["job_type"]


def place(job):
    """Group a job into one of PLACES. Remote wins, because it works from anywhere."""
    if job["work_mode"] == "remote":
        return "Remote"
    return "Berlin" if job["location"] == "Berlin" else "Outside Berlin"


def working_times(job):
    return job["working_time"].split("/") if job["working_time"] else ["not stated"]


def pay_group(job):
    return "not stated" if job["paid"] == "unknown" else job["paid"]


def sources(job):
    return (job["sources"] or "").split(" + ")


def filter_jobs(jobs, min_stars=1, search="", sports_only=False, new_only=False, **chosen):
    """Keep the jobs that match every filter. An empty filter means "all"."""
    values = {
        "sources": sources,
        "places": lambda job: [place(job)],
        "job_types": lambda job: [job_label(job)],
        "pay": lambda job: [pay_group(job)],
        "working_times": working_times,
        "statuses": lambda job: [job["status"]],
        "routes": lambda job: [job["route"]["route"]] if job["route"] else [],
    }
    words = search.lower().split()
    result = []
    for job in jobs:
        text = f"{job['title']} {job['company']} {job['description']}".lower()
        if (job["stars"] >= min_stars
                and (job["sports"] or not sports_only)
                and (job["is_new"] or not new_only)
                and all(word in text for word in words)
                and all(not wanted or set(wanted) & set(values[name](job))
                        for name, wanted in chosen.items())):
            result.append(job)
    return result


ARCHIVED = ("not available", "problem", "not interested")  # the same as database.ARCHIVED


def is_open(job):
    return job["status"] in OPEN


def is_archived(job):
    return job["status"] in ARCHIVED


def default_jobs(jobs, statuses):
    """Without a status filter, only the open jobs: applied, interview and rejected jobs have their own place.
    Archived jobs are never in the list, only in "Archived"."""
    return [job for job in jobs if not is_archived(job) and (job["status"] in statuses if statuses else is_open(job))]


VIEWS = {"open": "Open", "today": "New today", "ready": "Ready to apply", "applied": "Applied",
         "replies": "Replies & interviews", "all": "All jobs", "archived": "🗄️ Archived"}


def sort_into_views(jobs, drafts, today):
    """{view: jobs}. A job can be in several views, but each view is drawn on its own."""
    open_jobs = [job for job in jobs if is_open(job)]
    return {
        "open": open_jobs,
        "today": [job for job in open_jobs if job["first_seen"][:10] == today],
        "ready": [job for job in open_jobs if (drafts.get(job["id"]) or {}).get("state") == "ready"],
        "applied": [job for job in jobs if job["status"] == "applied"],
        "rejected": [job for job in jobs if job["status"] == "rejected"],  # shown closed inside "Applied"
        "replies": [job for job in jobs if job["status"] == "interview"],
        "all": [job for job in jobs if not is_archived(job)],
        "archived": [job for job in jobs if is_archived(job)],
    }


def is_important(reply):
    """Interviews, questions, and emails JobRadar is not sure about (the user has to decide)."""
    return reply["kind"] in IMPORTANT or not reply["certain"]


def split_replies(replies):
    """(important, rejections, quiet): quiet = confirmations and other emails, shown only on request."""
    important = [reply for reply in replies if is_important(reply)]
    rejections = [reply for reply in replies if not is_important(reply) and reply["kind"] == "rejection"]
    quiet = [reply for reply in replies if not is_important(reply) and reply["kind"] != "rejection"]
    return important, rejections, quiet


def waiting_important(replies):
    """Important replies not marked as done yet. Confirmations never count."""
    return [reply for reply in replies if is_important(reply) and not reply["seen"]]


def confirmed_jobs(replies):
    """Jobs whose application the company confirmed."""
    return {reply["job_id"] for reply in replies if reply["kind"] == "confirmation"}


def escape(text):
    """Show text exactly as written, even if it contains Markdown characters."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|$~<>:&])", r"\\\1", str(text))


def readable(description):
    """Job ads mix plain text and Markdown. Show them as simple lines and lists."""
    lines = []
    for line in description.splitlines():
        line = re.sub(r"\\([^\w\s])", r"\1", line).replace("**", "").strip()
        line = re.sub(r"^#+\s*", "", line)
        bullet = re.match(r"^[-*•·]\s+(.*)", line)
        lines.append(f"- {escape(bullet[1])}" if bullet else escape(line) + "  ")
    return "\n".join(lines)
