"""Collector for the free Arbeitnow job board API (https://www.arbeitnow.com)."""
import re
import time
from datetime import datetime, timezone

import requests

from collectors.common import (Job, detect_field, detect_job_type, detect_sports_field,
                               find_sports_company, html_to_text, make_session)

SOURCE = "arbeitnow"
API_URL = "https://www.arbeitnow.com/api/job-board-api"
MAX_PAGES = 30


def collect(profile, known_ids):
    """Return all matching jobs. The API has no search, so we filter ourselves."""
    session = make_session()
    jobs = {}
    for page in range(1, MAX_PAGES + 1):
        try:
            response = session.get(API_URL, params={"page": page}, timeout=30)
            response.raise_for_status()
        except requests.RequestException:
            if page == 1:
                raise
            # Usually the request limit. Keep what we have; newest jobs come first.
            print(f"  stopped early: page {page} did not load, older jobs may be missing")
            break
        offers = response.json()["data"]
        if not offers:
            break
        for offer in offers:
            job = _to_job(offer, profile)
            if job:
                jobs[job.source_id] = job
        time.sleep(2)  # the API is free and limits requests, so be polite
    return list(jobs.values())


def _to_job(offer, profile):
    """Turn one API result into a Job, or None if it does not fit."""
    title = offer["title"]
    # Their tags are often wrong, so only the title decides
    job_type = detect_job_type(title)
    sports_company = find_sports_company(offer["company_name"], profile["watchlist"])
    field = (detect_sports_field(title, profile) if sports_company
             else detect_field(title, profile["field_keywords"]))
    if not job_type or not field:
        return None

    location = offer.get("location") or ""
    in_berlin = bool(re.search(r"berlin|berlijn", location, re.IGNORECASE))
    if not in_berlin and not offer.get("remote") and not sports_company:
        return None

    types = " ".join(offer.get("job_types") or []).lower()
    working_time = []
    if re.search(r"part.?time|teilzeit", types):
        working_time.append("part-time")
    if re.search(r"full.?time|vollzeit", types):
        working_time.append("full-time")

    return Job(
        source=SOURCE,
        source_id=offer["slug"],
        title=title.strip(),
        company=sports_company or offer["company_name"],
        url=offer["url"],
        location="Berlin" if in_berlin else location,
        work_mode="remote" if offer.get("remote") else "unknown",
        job_type=job_type,
        field=field,
        occupation=", ".join(offer.get("tags") or []),
        description=html_to_text(offer.get("description")),
        working_time="/".join(working_time),
        posted_at=datetime.fromtimestamp(offer["created_at"], timezone.utc).date().isoformat(),
        sports=bool(sports_company),
    )
