"""Filter logic and text helpers for the dashboard (no Streamlit in here)."""
import re

WORKING_TIMES = ["part-time", "full-time", "not stated"]
PLACES = ["Berlin", "Remote", "Outside Berlin"]
PAY = ["paid", "unpaid", "not stated"]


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
