"""Collector for the JSearch API (OpenWeb Ninja): LinkedIn jobs and other job boards, found through Google for Jobs.

JobRadar never opens LinkedIn itself. The free plan has 200 requests a month, so every request is counted
before it is sent, the searches run at most once a day, and JobRadar stops at `monthly_limit` in profile.yaml.
"""
import json
import re
from contextlib import closing
from datetime import date
from urllib.parse import urlsplit

import requests

import apply_routes
import database
from collectors.common import Job, detect_field, detect_job_type, detect_sports_field, find_sports_company
from collectors.manual import clean_url
from config import env_value

SOURCE = "LinkedIn (API)"   # jobs published on LinkedIn; others get "JSearch (<job board>)"
PLAN = 200                  # requests a month in the free plan
PROVIDERS = {               # JSEARCH_PROVIDER in .env: where the key comes from
    "openwebninja": ("https://api.openwebninja.com/jsearch/search", lambda key: {"x-api-key": key}),
    "rapidapi": ("https://jsearch.p.rapidapi.com/search",
                 lambda key: {"X-RapidAPI-Key": key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}),
}
COMPANY_LINK = "Apply on the company website: "  # apply_routes.py starts from this link


# ---------------------------------------------------------------- budget

def usage(db, today=None):
    """{"month", "used", "day", "remaining"}: requests sent this month. "remaining" is what the API itself reported."""
    month = (today or date.today()).isoformat()[:7]
    saved = json.loads(database.get_setting(db, "jsearch_usage") or "{}")
    return saved if saved.get("month") == month else {"month": month, "used": 0, "day": "", "remaining": None}


def usage_text(db, limit):
    """For the dashboard: "LinkedIn (API): 37 of 200 requests this month". "" before the first request."""
    used = usage(db)
    if not used["used"]:
        return ""
    stop = " · JobRadar stops at {}".format(limit) if limit < PLAN else ""
    return f"LinkedIn (API): {used['used']} of {PLAN} requests this month{stop}"


def _count(db, today):
    used = usage(db, today)
    used.update(used=used["used"] + 1, day=today.isoformat())
    database.save_setting(db, "jsearch_usage", json.dumps(used))


def _remember_remaining(db, response):
    remaining = response.headers.get("x-ratelimit-requests-remaining")
    if remaining and remaining.isdigit():
        used = usage(db)
        used["remaining"] = int(remaining)
        database.save_setting(db, "jsearch_usage", json.dumps(used))


# ---------------------------------------------------------------- collecting

def collect(profile, known_ids, today=None):
    """Run the searches from profile.yaml once a day. Returns the matching jobs."""
    settings, today = profile["jsearch"], today or date.today()
    key = env_value("JSEARCH_API_KEY")
    if not key:
        print("  skipped: no JSEARCH_API_KEY in .env (see the README)")
        return []
    provider = (env_value("JSEARCH_PROVIDER") or "openwebninja").lower()
    if provider not in PROVIDERS:
        raise ValueError(f"JSEARCH_PROVIDER in .env must be one of: {', '.join(PROVIDERS)}")
    url, headers = PROVIDERS[provider]
    jobs = {}
    with closing(database.connect()) as db:
        if usage(db, today)["day"] == today.isoformat():
            print("  skipped: already searched today (the free plan has 200 requests a month)")
            return []
        for query in settings["searches"]:
            used = usage(db, today)
            if used["used"] >= settings["monthly_limit"] or used["remaining"] == 0:
                print(f"  stopped: {used['used']} requests this month, the limit is {settings['monthly_limit']}")
                break
            _count(db, today)  # counted before sending: a request that fails may still cost one
            # No automatic retries: every retry would use up the free requests
            response = requests.get(url, headers=headers(key), timeout=30, params=_parameters(query))
            _remember_remaining(db, response)
            if response.status_code in (401, 403):
                raise ValueError(f"JSearch refused the key (error {response.status_code}). Check JSEARCH_API_KEY in .env.")
            if response.status_code == 429:
                print("  stopped: JSearch says the request limit is reached")
                break
            response.raise_for_status()
            for offer in response.json().get("data") or []:
                job = to_job(offer, profile)
                if job:
                    jobs[job.source_id] = job
    return list(jobs.values())


def _parameters(query):
    parameters = {"query": query, "page": 1, "num_pages": 1, "country": "de", "date_posted": "week"}
    if "remote" in query.lower():
        parameters["work_from_home"] = "true"
    return parameters


def to_job(offer, profile):
    """Turn one JSearch result into a Job, or None if it does not fit. Same rules as the other collectors."""
    title, company = _plain(offer.get("job_title")), _plain(offer.get("employer_name"))
    if not title or not company or not offer.get("job_id"):
        return None
    job_type = detect_job_type(title)
    sports_company = find_sports_company(company, profile["watchlist"])
    field = detect_sports_field(title, profile) if sports_company else detect_field(title, profile["field_keywords"])
    if not job_type or not field:
        return None

    place = _place(", ".join(filter(None, [offer.get("job_city"), offer.get("job_state")])) or offer.get("job_location"))
    in_berlin = "berlin" in f"{place} {offer.get('job_location') or ''}".lower()
    remote = bool(offer.get("job_is_remote"))
    if not in_berlin and not remote and not sports_company:
        return None

    publisher = (offer.get("job_publisher") or "").strip()
    on_linkedin = "linkedin" in publisher.lower()
    options = offer.get("apply_options") or []
    link = _linkedin_link(offer, options) if on_linkedin else ""
    url = link or offer.get("job_apply_link") or offer.get("job_google_link") or ""
    if not url.startswith(("https://", "http://")):
        return None
    description = (offer.get("job_description") or "").strip()
    company_link = _company_link(options, url)
    if company_link:
        description += f"\n\n{COMPANY_LINK}{company_link}"
    types = " ".join(offer.get("job_employment_types") or [offer.get("job_employment_type") or ""]).upper()
    working_time = "/".join(name for word, name in (("PARTTIME", "part-time"), ("FULLTIME", "full-time")) if word in types)
    return Job(
        source=SOURCE if on_linkedin else f"JSearch ({publisher or 'other'})",
        source_id=str(offer["job_id"]),
        title=title,
        company=sports_company or company,
        url=url,
        location="Berlin" if in_berlin else place,
        work_mode="remote" if remote else "unknown",
        job_type=job_type,
        field=field,
        description=description,
        working_time=working_time,
        posted_at=(offer.get("job_posted_at_datetime_utc") or "")[:10],
        sports=bool(sports_company),
    )


def _plain(text):
    """One line without extra spaces: some titles come with line breaks."""
    return " ".join((text or "").split())


def _place(text):
    """"Berlin  (+ 1 weiterer Standort)  •  über Talent.com" -> "Berlin"."""
    text = re.split(r"\s+[•·]\s+", _plain(text))[0]
    return re.sub(r"\s*\(\+\s*\d+[^)]*\)", "", text).strip(" ,")


def _linkedin_link(offer, options):
    """The job's LinkedIn page, without tracking."""
    for link in [offer.get("job_apply_link") or ""] + [option.get("apply_link") or "" for option in options]:
        if re.search(r"(^|\.)linkedin\.com$", urlsplit(link).hostname or ""):
            try:
                return clean_url(link)
            except ValueError:
                continue
    return ""


def _company_link(options, url):
    """A link to apply on the company's own website (not a job board), or ""."""
    for option in options:
        link = option.get("apply_link") or ""
        host = urlsplit(link).hostname or ""
        if not link.startswith("https://") or link == url or apply_routes.route_of(link) == apply_routes.LINKEDIN:
            continue
        if any(host.endswith(paid) for paid in apply_routes.PAID_CLICKS):
            continue
        if option.get("is_direct") or apply_routes.route_of(link) in apply_routes.FORMS:
            return link
    return ""
