"""Rule-based ranking: 1 to 5 stars and a short reason for every job.

How the stars are made
  1. Skill match sets the base: strong, good or weak.
  2. Every weakness takes off half a point. Rounded down, one weakness turns a
     strong match from 4 into 3 stars.
  3. Some things set a maximum (German level, IT support).
  4. Football / sports-tech: 5 stars if the job fits, otherwise at most 4.

Nothing is stored: ranks are calculated when jobs are shown, so changes in
profile.yaml work immediately.
"""
import re
from datetime import date, timedelta

from collectors.common import detect_field
from ranking import facts

BASE_SCORE = {"strong": 4.4, "good": 3.6, "weak": 2.4}
SKILL_POINTS = {"strong": 3, "good": 2, "basic": 1}
POINTS_FOR_STRONG_MATCH = 3
WEAKNESS = 0.5
SPORTS_BONUS = 1.5
OLD_AD = timedelta(days=270)


def rank_jobs(rows, profile):
    """Return (visible jobs, hidden jobs), best first."""
    jobs = [rank_job(dict(row), profile) for row in rows]
    jobs.sort(key=lambda job: job["posted_at"] or "", reverse=True)
    interest = {field: -place for place, field in enumerate(profile["fields"])}
    jobs.sort(key=lambda job: (job["stars"], job["score"], job["english"],
                               interest.get(job["field"], -99)), reverse=True)
    return [j for j in jobs if not j["hidden"]], [j for j in jobs if j["hidden"]]


def rank_job(job, profile):
    """Add stars, reason, facts and 'hidden' (why it is not shown, or '') to a job."""
    text = job["description"] or ""
    add_facts(job, text)
    job["hidden"] = _why_hidden(job, profile)

    skills = matching_skills(f"{job['title']}\n{text}", profile)
    points = sum(SKILL_POINTS[profile["skills"][skill]] for skill in skills)
    off_topic = _contains(job["title"], profile["off_topic_words"])
    loose = job["field"] in ("loose fit", "other")
    fit = ("weak" if off_topic or loose or not points
           else "strong" if points >= POINTS_FOR_STRONG_MATCH else "good")

    score = BASE_SCORE[fit]
    reasons = [f"{fit} skill match" + (f" ({', '.join(re.sub(r' [(].*', '', s) for s in skills[:4])})" if skills else "")]
    if off_topic:
        reasons.append(f"mostly {off_topic}")

    weaknesses = _weaknesses(job, profile)
    score -= WEAKNESS * sum(weight for _, weight in weaknesses)
    if job["location"] == "Berlin":
        reasons.append("Berlin")
    reasons += [name for name, _ in weaknesses]

    if job["sports"]:
        football = profile["football"]
        if fit == "weak":
            score = min(score + SPORTS_BONUS, football["max_stars_if_bad_fit"] + 0.9)
        else:
            score = football["stars_if_good_fit"]
        reasons.insert(0, "football / sports-tech")
    else:
        limit = profile["german_max_stars"].get(job["german"])
        if limit:
            score = min(score, limit + 0.9)
        if _contains(job["title"], profile["low_priority_roles"]):
            score = min(score, 2.5)
            reasons.append("IT support (low priority)")
        score = min(score, 4.9)  # 5 stars are only for sports companies

    if job["posted_at"] and job["posted_at"] < (date.today() - OLD_AD).isoformat():
        reasons.append("old ad, check if still open")

    job["score"] = round(score, 2)
    job["stars"] = max(1, int(score))
    job["reason"] = " · ".join(reasons)
    return job


def add_facts(job, text):
    job["english"] = facts.is_english(text)
    job["german"] = facts.german_level(text)
    job["work_mode"] = facts.real_work_mode(job["work_mode"], text)
    job["hours"] = facts.hours_per_week(f"{job['title']}\n{text}")
    job["paid"], job["pay"] = facts.pay(job["pay"], job["job_type"], f"{job['title']}\n{text}")
    job["duration"] = facts.duration(job["duration"], text)
    job["start_date"] = facts.start_date(job["start_date"], text)
    job["min_semester"] = facts.minimum_semester(text)
    job["only_mandatory"] = (job["job_type"] != "Werkstudent"
                             and facts.only_mandatory(job["job_type"], job["title"], text))


def _why_hidden(job, profile):
    if "manual" in (job.get("sources") or ""):
        return ""  # the user added it on purpose
    if job["working_time"] == "full-time" and not profile["availability"]["full_time_internships"]:
        return "full-time"
    if job["location"] != "Berlin" and job["work_mode"] != "remote" and not job["sports"]:
        return "not remote and not in Berlin"
    if _contains(job["company"], profile["exclusions"]["companies"]):
        return "excluded company"
    return ""


def _weaknesses(job, profile):
    """List of (short text, weight)."""
    found = []
    if job["location"] != "Berlin":
        found.append(("remote" if job["work_mode"] == "remote" else f"not in Berlin ({job['location']})", 1))
    if job["german"] == "native":
        found.append(("⚠ native-level German required", 1))
    elif job["german"] == "fluent":
        found.append(("⚠ fluent German required", 1))
    if job["min_semester"] and job["min_semester"] > profile["student"]["semester"]:
        found.append((f"⚠ from semester {job['min_semester']}", 1))
    if job["working_time"] == "full-time" and not profile["availability"]["full_time_internships"]:
        found.append(("⚠ full-time only", 1))
    if job["hours"] and job["job_type"] == "Werkstudent":
        mine = profile["availability"]["werkstudent_hours_per_week"]
        if job["hours"][1] < mine["min"] or job["hours"][0] > mine["max"]:
            found.append((f"⚠ {format_hours(job['hours'])} does not fit your hours", 1))
    return found


def matching_skills(text, profile):
    """My skills that the ad mentions, best first."""
    aliases = profile["skill_aliases"]
    found = [skill for skill in profile["skills"]
             if detect_field(text, {skill: aliases.get(skill, [skill])})]
    return sorted(found, key=lambda skill: -SKILL_POINTS[profile["skills"][skill]])


def _contains(text, words):
    """Return the first word found in the text (whole words), or ''. "IT-Support" = "IT Support"."""
    text = text.replace("-", " ")
    for word in words:
        if re.search(rf"(?<!\w){re.escape(word.replace('-', ' '))}(?!\w)", text, re.IGNORECASE):
            return word
    return ""


def format_hours(hours):
    low, high = hours
    if low == high:
        return f"{low} h/week"
    return f"{low}-{high} h/week" if low else f"max {high} h/week"
