"""Collector for the Bundesagentur für Arbeit Jobsuche API.

The API is public but not officially documented, so versions can change:
search works on v6 and job details on v4 (checked December 2026).
"""
import base64
import re
import time

import requests

from collectors.common import (Job, detect_field, detect_job_type, detect_sports_field,
                               find_sports_company, make_session)

SOURCE = "bundesagentur"
BASE_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}  # public key used by the website, not a secret
PAGE_SIZE = 200
MAX_PAGES = 25
# Consulting firms also use this occupation for tax and audit jobs
VAGUE_OCCUPATIONS = {"IT-Berater/in"}

BERLIN = {"wo": "Berlin", "umkreis": 0}
SEARCHES = [
    {"angebotsart": 34, **BERLIN},  # 34 = internships, trainees, student jobs
    *[{"was": word, **BERLIN} for word in
      ["Werkstudent", "Working Student", "Praktikum", "Internship", "Intern"]],
    # All of Germany: only fully remote jobs and sports companies are kept from these
    *[{"was": word} for word in
      ["Werkstudent", "Working Student", "Pflichtpraktikum", "Praktikum remote", "Internship"]],
]


def collect(profile, known_ids):
    """Return all matching jobs. Descriptions are only loaded for new ones."""
    session = make_session()
    session.headers.update(HEADERS)
    jobs = {}
    for search in SEARCHES:
        for offer in _search(session, search):
            job = _to_job(offer, profile)
            if job:
                jobs[job.source_id] = job

    for job in jobs.values():
        if job.source_id not in known_ids:
            job.description = _load_description(session, job.source_id)
            time.sleep(0.1)
    return list(jobs.values())


def _search(session, params):
    for page in range(1, MAX_PAGES + 1):
        response = session.get(f"{BASE_URL}/v6/jobs", timeout=30,
                               params={**params, "size": PAGE_SIZE, "page": page})
        response.raise_for_status()
        offers = response.json().get("ergebnisliste", [])
        yield from offers
        if len(offers) < PAGE_SIZE:
            return
        time.sleep(0.2)


def _load_details(session, source_id):
    encoded = base64.b64encode(source_id.encode()).decode()
    response = session.get(f"{BASE_URL}/v4/jobdetails/{encoded}", timeout=30)
    response.raise_for_status()
    return response.json()


def _load_description(session, source_id):
    try:
        return _load_details(session, source_id).get("stellenangebotsBeschreibung") or ""
    except (requests.RequestException, ValueError):
        return ""  # the next run tries again


def external_url(source_id):
    """The employer's or job board's page for this job, or "" if it exists only here."""
    session = make_session()
    session.headers.update(HEADERS)
    try:
        return _load_details(session, source_id).get("externeURL") or ""
    except requests.HTTPError as error:
        if error.response.status_code == 404:
            return ""  # the job is offline
        raise


def _to_job(offer, profile):
    """Turn one API result into a Job, or None if it does not fit."""
    title = offer.get("stellenangebotsTitel", "")
    occupation = offer.get("hauptberuf", "")
    job_type = detect_job_type(title)
    sports_company = find_sports_company(offer.get("firma", ""), profile["watchlist"])
    field = (detect_sports_field(title, profile) if sports_company
             else detect_field(title, profile["field_keywords"]))
    if not field and occupation not in VAGUE_OCCUPATIONS:
        field = detect_field(occupation, profile["field_keywords"])
    if not job_type or not field:
        return None

    cities = [place.get("adresse", {}).get("ort", "") for place in offer.get("stellenlokationen", [])]
    in_berlin = any(city.startswith("Berlin") for city in cities)
    work_mode = _work_mode(offer, title)
    if not in_berlin and work_mode != "remote" and not sports_company:
        return None

    source_id = offer["referenznummer"]
    months = offer.get("befristungInMonaten")
    return Job(
        source=SOURCE,
        source_id=source_id,
        title=title.strip(),
        company=sports_company or offer.get("firma", ""),
        url=f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{source_id}",
        location="Berlin" if in_berlin else (cities[0] if cities else ""),
        work_mode=work_mode,
        job_type=job_type,
        field=field,
        occupation=occupation,
        working_time=_working_time(offer),
        pay=_pay(offer),
        start_date=offer.get("eintrittszeitraum", {}).get("von", ""),
        duration=f"{months} months" if months else "",
        posted_at=offer.get("datumErsteVeroeffentlichung", ""),
        sports=bool(sports_company),
    )


def _work_mode(offer, title):
    if offer.get("homeofficeprozent") == 100 or re.search(
            r"\b(full[y-]*|100\s*%)\s*(remote|home\s?-?office)|[-–(|,]\s*remote\b", title, re.IGNORECASE):
        return "remote"
    if offer.get("homeofficemoeglich"):
        return "hybrid"
    return "on-site" if offer.get("homeofficemoeglich") is False else "unknown"


def _working_time(offer):
    part_time = any(value is True for key, value in offer.items()
                    if key.startswith("arbeitszeitTeilzeit"))
    names = ["part-time"] * part_time + ["full-time"] * bool(offer.get("arbeitszeitVollzeit"))
    return "/".join(names)


def _pay(offer):
    low = offer.get("gehaltsspanneVon") or offer.get("festgehalt")
    high = offer.get("gehaltsspanneBis")
    if not low:
        return ""
    unit = {"STUNDENLOHN": "hour", "MONATSGEHALT": "month", "JAHRESGEHALT": "year"}.get(
        offer.get("verguetungsangabe"))
    amount = f"{low:.10g}-{high:.10g}" if high and high != low else f"{low:.10g}"
    return f"{amount} €" + (f"/{unit}" if unit else "")
